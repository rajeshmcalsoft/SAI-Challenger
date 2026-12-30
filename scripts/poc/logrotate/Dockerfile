# SAI-Challenger PoC: add size-based log rotation on top of an existing target image.
# Only adds three files; SAI, syncd, saiserver and VPP stay exactly as in the base image.
# Build it with scripts/poc/logrotate_images.sh, which stages these files with fixed modes.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
LABEL sai-poc.logrotate="1"
# fail the build if a future base image lacks what the loop and the rule need
RUN test -x /usr/sbin/logrotate && test -x /usr/bin/pkill && test -x /usr/bin/gzip && test -d /var/lib/logrotate
COPY logrotate.conf /etc/logrotate-sai-poc.conf
COPY sai-poc-logrotate-loop.sh /usr/local/bin/sai-poc-logrotate-loop.sh
COPY supervisord.conf /etc/supervisor/conf.d/sai-poc-logrotate.conf
