#!/bin/bash
# SAI-Challenger PoC: run logrotate every 10 minutes; the target containers have no cron.
# Started by supervisord from /etc/supervisor/conf.d/sai-poc-logrotate.conf.
# Rule: /etc/logrotate-sai-poc.conf. Source: scripts/poc/logrotate/ in the repo.
while true; do
    /usr/sbin/logrotate -s /var/lib/logrotate/sai-poc.status /etc/logrotate-sai-poc.conf
    sleep 600
done
