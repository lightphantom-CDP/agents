{{- define "lii.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "lii.fullname" -}}
{{- printf "%s-%s" .Release.Name (include "lii.name" .) | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "lii.labels" -}}
app.kubernetes.io/name: {{ include "lii.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/part-of: leo-investment-intelligence
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "lii.selector" -}}
app.kubernetes.io/name: {{ include "lii.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "lii.secretName" -}}
{{- if .Values.secrets.existingSecret -}}
{{- .Values.secrets.existingSecret -}}
{{- else -}}
{{- printf "%s-tokens" (include "lii.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "lii.apiUrl" -}}
http://{{ include "lii.fullname" . }}-api:{{ .Values.api.port }}
{{- end -}}
