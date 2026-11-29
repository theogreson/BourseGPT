#!/bin/sh
# VM1: containers on the backend bridge may open new connections to PostgreSQL on VM2 only.
# Everything else they try to send out of the bridge is dropped (no internet, no other VNet
# host). Docker evaluates DOCKER-USER before its own rules and never flushes it.
# Installed as /usr/local/sbin/boursegpt-docker-egress, run by boursegpt-docker-egress.service.
set -eu
BRIDGE=br-bgpt-back
DB=10.10.2.4

iptables -N BGPT-EGRESS 2>/dev/null || iptables -F BGPT-EGRESS
iptables -A BGPT-EGRESS -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A BGPT-EGRESS -d "$DB" -p tcp --dport 5432 -j RETURN
iptables -A BGPT-EGRESS -j LOG --log-prefix "bgpt-egress-drop: " -m limit --limit 6/min
iptables -A BGPT-EGRESS -j DROP

iptables -C DOCKER-USER -i "$BRIDGE" ! -o "$BRIDGE" -j BGPT-EGRESS 2>/dev/null \
    || iptables -I DOCKER-USER 1 -i "$BRIDGE" ! -o "$BRIDGE" -j BGPT-EGRESS
echo "boursegpt: egress from $BRIDGE limited to $DB:5432"
