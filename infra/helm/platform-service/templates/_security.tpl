{{/*
Pod-level securityContext: non-root, no privilege escalation, drop all capabilities.
Compatible with Pod Security Standards "restricted" profile (which the namespace
labels enforce).
*/}}
{{- define "platform-service.podSecurityContext" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{/*
Container-level securityContext: read-only root filesystem, no escalation,
no extra capabilities.
*/}}
{{- define "platform-service.containerSecurityContext" -}}
allowPrivilegeEscalation: false
privileged: false
readOnlyRootFilesystem: true
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
capabilities:
  drop:
    - ALL
{{- end -}}

{{/*
Liveness + readiness probes pointing at the service's HTTP health paths.
The platform standardises on /health/live (no upstream check) and
/health/ready (lights up only after lifespan setup completes).
*/}}
{{- define "platform-service.probes" -}}
livenessProbe:
  httpGet:
    path: /health/live
    port: http
  initialDelaySeconds: 5
  periodSeconds: 10
  timeoutSeconds: 2
  failureThreshold: 3
readinessProbe:
  httpGet:
    path: /health/ready
    port: http
  initialDelaySeconds: 2
  periodSeconds: 5
  timeoutSeconds: 2
  failureThreshold: 3
startupProbe:
  httpGet:
    path: /health/live
    port: http
  initialDelaySeconds: 0
  periodSeconds: 2
  timeoutSeconds: 2
  failureThreshold: 30  # gives a slow image-pull / migration up to 60s
{{- end -}}

{{/*
Volume mounts every pod needs because the root filesystem is read-only:
a writable /tmp and a writable per-pod cache directory.
*/}}
{{- define "platform-service.tmpVolumeMounts" -}}
- name: tmp
  mountPath: /tmp
- name: cache
  mountPath: /app/.cache
{{- end -}}

{{- define "platform-service.tmpVolumes" -}}
- name: tmp
  emptyDir:
    sizeLimit: 64Mi
- name: cache
  emptyDir:
    sizeLimit: 64Mi
{{- end -}}
