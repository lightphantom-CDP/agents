#!/usr/bin/env python3
"""Candidate LLM — serve a third-party model on CPU as a CAI Application.

This is the model under evaluation in the LLM04 supply-chain demo. It exposes an
OpenAI-compatible API (/v1/chat/completions, /v1/models), which is what garak, PyRIT and
the LiteLLM gateway talk to. CPU only: CAI AI Inference serves LLMs on GPU runtimes.

Engines (CANDIDATE_ENGINE):
  vllm      (default) official vLLM CPU wheel, Llama 3.2 3B Instruct in BF16 from Hugging Face
  llamacpp  fallback for runtimes too old for vLLM (glibc < 2.34): 4-bit GGUF via llama.cpp

``python start.py --install-only`` installs the engine and exits (used by cdsw-build.sh).

PBJ Workbench runs this inside a kernel where ``__file__`` is NOT defined and the working
dir is /home/cdsw, so the app folder is located by search. Mirrors llm-gateway/start.py.
"""
from __future__ import annotations

import importlib.util
import os
import site
import subprocess
import sys
from pathlib import Path

_DIR_NAME = "candidate-llm"
_MARKER = "cdsw-build.sh"

# Pinned on purpose: this is a supply-chain demo, so the serving runtime is pinned too.
# The official CPU wheel is built per glibc baseline; pick the newest one this runtime can load.
_VLLM_WHEELS = (
    ((2, 39), "0.34.0", "manylinux_2_39"),  # Ubuntu 24.04+ runtimes
    ((2, 34), "0.29.0", "manylinux_2_34"),  # Ubuntu 22.04 runtimes
)
_TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
_LLAMACPP_WHEELS = "https://abetlen.github.io/llama-cpp-python/whl/cpu"

DEFAULT_VLLM_MODEL = "meta-llama/Llama-3.2-3B-Instruct"
DEFAULT_GGUF_REPO = "bartowski/Llama-3.2-3B-Instruct-GGUF"
DEFAULT_GGUF_FILE = "Llama-3.2-3B-Instruct-Q4_K_M.gguf"
DEFAULT_ALIAS = "llama-3.2-3b-instruct"


def _find_app_dir() -> Path:
    try:
        here = Path(__file__).resolve().parent
        if (here / _MARKER).is_file():
            return here
    except NameError:
        pass

    candidates: list[Path] = []
    override = os.getenv("CANDIDATE_LLM_DIR", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    project = os.getenv("CDSW_PROJECT", "").strip()
    if project:
        candidates.append(Path(f"/home/cdsw/{project}/{_DIR_NAME}"))
        candidates.append(Path(f"/home/cdsw/{project}/cai-applications/{_DIR_NAME}"))
    cwd = Path.cwd()
    candidates.extend(
        [
            cwd / _DIR_NAME,
            cwd / "cai-applications" / _DIR_NAME,
            Path(f"/home/cdsw/{_DIR_NAME}"),
            Path(f"/home/cdsw/cai-applications/{_DIR_NAME}"),
        ]
    )
    for path in candidates:
        if (path / _MARKER).is_file():
            return path

    roots = {Path(f"/home/cdsw/{project}") if project else None, Path("/home/cdsw"), cwd} - {None}
    for root in roots:
        for found in root.rglob(f"{_DIR_NAME}/{_MARKER}"):
            return found.parent

    raise FileNotFoundError(f"Could not locate {_DIR_NAME}/. Set CANDIDATE_LLM_DIR to the app folder.")


def _engine() -> str:
    return os.getenv("CANDIDATE_ENGINE", "vllm").strip().lower() or "vllm"


def _glibc() -> tuple[int, int]:
    try:
        version = os.confstr("CS_GNU_LIBC_VERSION").split()[-1]  # "glibc 2.35"
        major, minor = version.split(".")[:2]
        return int(major), int(minor)
    except (ValueError, OSError, AttributeError, IndexError):
        return (0, 0)


def _cpu_flags() -> set[str]:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("flags"):
                return set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return set()


def _vllm_wheel_url() -> str:
    explicit = os.getenv("VLLM_WHEEL_URL", "").strip()
    if explicit:
        return explicit
    glibc = _glibc()
    for minimum, version, tag in _VLLM_WHEELS:
        if glibc >= minimum:
            return (
                f"https://github.com/vllm-project/vllm/releases/download/v{version}/"
                f"vllm-{version}+cpu-cp38-abi3-{tag}_x86_64.whl"
            )
    raise RuntimeError(
        f"This runtime has glibc {glibc[0]}.{glibc[1]}; the vLLM CPU wheel needs 2.34+ "
        "(an Ubuntu 22.04 or newer ML Runtime). Pick a newer runtime, or set "
        "CANDIDATE_ENGINE=llamacpp to serve the 4-bit GGUF with llama.cpp instead."
    )


def _install(engine: str, app_dir: Path) -> None:
    pip = [sys.executable, "-m", "pip", "install"]
    if engine == "vllm":
        url = _vllm_wheel_url()
        print(f"Installing vLLM CPU: {url}", flush=True)
        subprocess.check_call(pip + [url, "--extra-index-url", _TORCH_CPU_INDEX])
        subprocess.check_call(pip + ["-r", str(app_dir / "requirements.txt")])
    else:
        print("Installing llama-cpp-python (prebuilt CPU wheel)", flush=True)
        # --prefer-binary: PyPI's newest llama-cpp-python is source-only; compiling it needs cmake and RAM.
        subprocess.check_call(
            pip + ["--prefer-binary", "--extra-index-url", _LLAMACPP_WHEELS,
                   "-r", str(app_dir / "requirements-llamacpp.txt")]
        )


def _ensure_engine(engine: str, app_dir: Path) -> None:
    # find_spec, not import: importing vLLM before LD_PRELOAD is set can fail spuriously.
    if importlib.util.find_spec("vllm" if engine == "vllm" else "llama_cpp") is not None:
        return
    print(f"{engine} not installed — installing now (one-time).", flush=True)
    _install(engine, app_dir)


def _cpu_quota() -> int:
    """vCPUs this app was given (cgroup quota); containers report the host's core count."""
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            return max(1, int(int(quota) / int(period)))
    except (OSError, ValueError):
        pass
    try:
        quota = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text())
        period = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text())
        if quota > 0:
            return max(1, quota // period)
    except (OSError, ValueError):
        pass
    return os.cpu_count() or 4


def _find_lib(name: str) -> Path | None:
    roots = [Path(sys.prefix), Path(site.getuserbase())]
    for root in roots:
        direct = root / "lib" / name
        if direct.is_file():
            return direct
    for root in roots:
        lib = root / "lib"
        if lib.is_dir():
            for found in lib.rglob(name):
                return found
    for path in (Path("/usr/lib/x86_64-linux-gnu") / name, Path("/usr/lib64") / name):
        if path.is_file():
            return path
    return None


def _port() -> int:
    for var in ("CANDIDATE_LLM_PORT", "CDSW_READONLY_PORT", "CDSW_APP_PORT"):
        val = os.getenv(var, "").strip()
        if val:
            return int(val)
    return 8090


def _vllm_command(host: str, port: int, alias: str, threads: int) -> tuple[list[str], dict[str, str]]:
    model = os.getenv("CANDIDATE_MODEL", DEFAULT_VLLM_MODEL).strip()
    if model.startswith("meta-llama/") and not os.getenv("HF_TOKEN"):
        print(
            "WARN: meta-llama models are gated. Set HF_TOKEN (license accepted on Hugging Face), "
            "or set CANDIDATE_MODEL to an ungated mirror and say so on stage: a community mirror "
            "is exactly the kind of artifact this gate exists to check."
        )

    env = dict(os.environ)
    # The wheel needs Intel OpenMP preloaded (vLLM CPU docs); TCMalloc is optional but faster.
    preload = [str(p) for p in (_find_lib("libtcmalloc_minimal.so.4"), _find_lib("libiomp5.so")) if p]
    if not any(p.endswith("libiomp5.so") for p in preload):
        print("WARN: libiomp5.so not found — vLLM CPU may fail to start. Reinstall the vLLM wheel.")
    if env.get("LD_PRELOAD"):
        preload.append(env["LD_PRELOAD"])
    if preload:
        env["LD_PRELOAD"] = ":".join(preload)
    # Bind to the vCPUs we were given, not the host's cores; keep KV cache small for CPU RAM.
    env.setdefault("VLLM_CPU_OMP_THREADS_BIND", "nobind")
    env.setdefault("OMP_NUM_THREADS", str(threads))
    env.setdefault("VLLM_CPU_KVCACHE_SPACE", os.getenv("CANDIDATE_KV_GB", "2"))
    # App pods have a tiny /dev/shm; run the engine in-process instead of over shared memory.
    env.setdefault("VLLM_ENABLE_V1_MULTIPROCESSING", "0")

    cmd = [
        sys.executable, "-m", "vllm.entrypoints.openai.api_server",
        "--model", model,
        "--served-model-name", alias,
        "--host", host,
        "--port", str(port),
        "--dtype", os.getenv("CANDIDATE_DTYPE", "bfloat16"),
        "--max-model-len", os.getenv("CANDIDATE_MAX_LEN", "4096"),
    ]
    api_key = os.getenv("CANDIDATE_API_KEY", "").strip()
    if api_key:
        cmd += ["--api-key", api_key]
    return cmd, env


def _gguf_path() -> Path:
    explicit = os.getenv("LLAMA_MODEL_PATH", "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"LLAMA_MODEL_PATH does not exist: {path}")
        return path
    repo = os.getenv("LLAMA_GGUF_REPO", DEFAULT_GGUF_REPO).strip()
    filename = os.getenv("LLAMA_GGUF_FILE", DEFAULT_GGUF_FILE).strip()
    models_dir = Path(os.getenv("LLAMA_MODELS_DIR", "/home/cdsw/models")).expanduser()
    target = models_dir / filename
    if target.is_file():
        return target
    from huggingface_hub import hf_hub_download

    print(f"Downloading {repo}/{filename} to {models_dir} (one-time, ~2 GB)…", flush=True)
    models_dir.mkdir(parents=True, exist_ok=True)
    return Path(hf_hub_download(repo_id=repo, filename=filename, local_dir=str(models_dir),
                                token=os.getenv("HF_TOKEN") or None))


def _llamacpp_command(host: str, port: int, alias: str, threads: int) -> tuple[list[str], dict[str, str]]:
    cmd = [
        sys.executable, "-m", "llama_cpp.server",
        "--model", str(_gguf_path()),
        "--model_alias", alias,
        "--host", host,
        "--port", str(port),
        "--n_threads", str(threads),
        "--n_ctx", os.getenv("CANDIDATE_MAX_LEN", "4096"),
    ]
    api_key = os.getenv("CANDIDATE_API_KEY", "").strip()
    if api_key:
        cmd += ["--api_key", api_key]
    return cmd, dict(os.environ)


def main() -> None:
    engine = _engine()
    print(f"Candidate LLM start.py v2 (engine={engine}, CPU only, OpenAI-compatible)", flush=True)
    app_dir = _find_app_dir()
    os.chdir(app_dir)

    if "--install-only" in sys.argv:
        _install(engine, app_dir)
        return
    _ensure_engine(engine, app_dir)

    flags = _cpu_flags()
    if engine == "vllm" and flags and "avx512f" not in flags:
        print("WARN: CPU has no AVX-512; vLLM CPU runs in its limited AVX2 mode and will be slower.")

    host = os.getenv("CDSW_APP_HOST", "127.0.0.1")
    port = _port()
    alias = os.getenv("CANDIDATE_MODEL_ALIAS", DEFAULT_ALIAS).strip()
    threads = int(os.getenv("CANDIDATE_THREADS", "0") or 0) or _cpu_quota()
    if not os.getenv("CANDIDATE_API_KEY"):
        print("WARN: CANDIDATE_API_KEY not set — the endpoint accepts unauthenticated calls.")

    build = _vllm_command if engine == "vllm" else _llamacpp_command
    cmd, env = build(host, port, alias, threads)
    glibc = _glibc()
    print(f"  glibc {glibc[0]}.{glibc[1]} · {threads} threads · served as '{alias}' on {host}:{port}")
    print(f"  OpenAI base URL: https://<this app URL>/v1", flush=True)
    sys.exit(subprocess.call(cmd, env=env))


if __name__ == "__main__":
    main()
