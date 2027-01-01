# Render Free memory changes

The Render service was reported to exceed its 512 MB limit. These changes have
not been verified on Render; do not assume the local results guarantee that the
service will fit or remain responsive under real traffic.

The production container uses one Uvicorn worker and one thread for common
numeric runtimes. In production, a per-process async limiter admits one API
workload at a time, with at most seven additional requests waiting; overload
returns HTTP 503 with Retry-After. Authentication liveness and logout remain
outside the queue. This is not a distributed rate limiter and does not replace
the ingress protections in ingress_security.md. Do not override the container
start command with multiple workers on the 512 MB instance.

The image build computes the existing isolated aggregate evaluation after
frozen-artifact verification and stores only its aggregate JSON in the
root-owned image. This avoids launching concurrent scientific Python processes
at runtime. Local development without that file retains the isolated subprocess.
The frontend loads evaluation only on entering Evaluation and serializes
investigation reads. LightGBM's native Tree SHAP contributions are compared
against TreeExplainer by the regression test. The dataset, model and saved
benchmark files remain unchanged.

On Windows/Python 3.11 with the existing dependencies and single-thread numeric
settings, the original direct account-and-transaction sequence reached
479.8 MiB peak working set and 481.8 MiB peak process commit. An optimized
direct sequence completed under a 512 MiB Windows job commit limit at
416.3 MiB peak working set and 426.3 MiB peak process commit. A separate
authenticated in-process HTTP run under that limit sent five overlapping
account and transaction requests; all returned 200. Its Windows job peak
commit was 438.2 MiB, and 32 public health probes had a maximum latency of
0.736 seconds. These are local Windows measurements, not Linux cgroup or hosted
results, and the test used disposable local authentication rather than
PostgreSQL. Times vary with the host and workload.

For an approved redeployment, build a new backend image from the reviewed
commit using the independently trusted freeze hash described in
production_runbook.md; deploy the compatible frontend commit as well. Retain
the previous image and frontend for rollback. Check Render Events and memory
metrics, then exercise an authenticated account explanation and graph, a
transaction trace and accounting, Evaluation, and repeated health probes.
Confirm the existing TLS, origin-secret, cookie, CSRF and database settings.
If memory approaches the limit or health probes fail, roll back and investigate;
these changes do not establish adequate production capacity.
