# Wazuh integration (customer-owned SIEM)

LII pushes security events to the customer's Wazuh; it never needs credentials to Wazuh itself.

## Transports

| Transport | LII setting | Wazuh side |
|---|---|---|
| JSON log file (default) | `LII_WAZUH_LOG_PATH=/var/log/lii/lii-security.json` | Wazuh agent with the `localfile` block below |
| Syslog TCP/UDP | `LII_WAZUH_SYSLOG_HOST`, `LII_WAZUH_SYSLOG_PORT`, `LII_WAZUH_SYSLOG_PROTOCOL` | `remote` syslog listener on the manager + `decoders/lii_decoders.xml` |

In Kubernetes the Helm chart writes the JSON file to a shared volume; run the Wazuh agent as a sidecar
(`wazuhAgent.enabled=true`) or point syslog at the manager.

### Agent `localfile` (ossec.conf on the agent)

```xml
<localfile>
  <log_format>json</log_format>
  <location>/var/log/lii/lii-security.json</location>
  <label key="@source">lii</label>
</localfile>
```

### Manager syslog listener (ossec.conf on the manager)

```xml
<remote>
  <connection>syslog</connection>
  <port>514</port>
  <protocol>tcp</protocol>
  <allowed-ips>10.0.0.0/8</allowed-ips>
</remote>
```

## Install decoders and rules

```bash
sudo cp decoders/lii_decoders.xml /var/ossec/etc/decoders/
sudo cp rules/lii_rules.xml /var/ossec/etc/rules/
sudo systemctl restart wazuh-manager
```

Test with `wazuh-logtest` using a line from `sample_events.jsonl`:

```bash
sudo /var/ossec/bin/wazuh-logtest < sample_events.jsonl
```

## Rule map

| Rule | Level | Fires on |
|---|---|---|
| 100110-100113 | 5-12 | Findings by severity |
| 100120-100124 | 12-13 | Indirect injection, RAG poisoning, MCP poisoning, unauthorized decision, exfiltration |
| 100125 | 12 | Three or more findings in the same session within five minutes |
| 100130 / 100131 | 12 / 14 | Incident declared / critical incident declared |
| 100140 | 10 | Containment control applied |
| 100141 / 100142 | 9 / 11 | AWC action needs manual execution / failed |
| 100150 / 100151 | 6 / 5 | Recovery completed / false positive |

Every event carries `lii.nist` with the CSF 2.0 / AI RMF outcome ids the activity evidences, so SOC
dashboards can group alerts by framework outcome.

## Delivery assurance

Each event is stored in LII's `siem_outbox` with its delivery result
(`GET /api/siem/outbox`); failed deliveries are retried with `POST /api/siem/retry`. Delivery itself is
recorded in the audit ledger (`siem.delivered`, mapped to DE.AE-06 / RS.CO-02).
