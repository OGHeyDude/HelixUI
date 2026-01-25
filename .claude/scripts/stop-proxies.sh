#!/bin/bash
# Stop H-Claude proxy servers

echo "=== Stopping H-Claude Proxies ==="
echo ""

stop_port() {
    local port=$1
    local name=$2
    local pids=$(lsof -ti:$port 2>/dev/null)
    if [ -n "$pids" ]; then
        echo "$pids" | xargs kill 2>/dev/null
        echo "$name ($port): Stopped"
    else
        echo "$name ($port): Not running"
    fi
}

# Proxies (ports 2407, 2410-2414)
stop_port 2407 "HC-Image"
stop_port 2410 "HC-Opus"
stop_port 2411 "HC-Pro"
stop_port 2412 "HC-Flash"
stop_port 2413 "HC-Flash-light"
stop_port 2414 "HC-Open"

echo ""
echo "All proxies stopped."
