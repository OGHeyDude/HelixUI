#!/bin/bash
# Start H-Claude proxy servers
# Runs 6 role-based proxies on ports 2407, 2410-2414

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
LOG_DIR="/tmp/h-claude"

mkdir -p "$LOG_DIR"

echo "=== Starting H-Claude Proxies ==="
echo ""

# Check if already running
check_port() {
    lsof -ti:$1 > /dev/null 2>&1
}

# Start HC-Opus (2410) - Claude Opus for heavy reasoning
if check_port 2410; then
    echo "HC-Opus (2410): Already running"
else
    cd "$PROJECT_ROOT/HC-Proxies/HC-Opus"
    nohup node server.js > "$LOG_DIR/hc-opus.log" 2>&1 &
    echo "HC-Opus (2410): Started (PID: $!)"
fi

# Start HC-Pro (2411) - Gemini Pro for reasoning/QA
if check_port 2411; then
    echo "HC-Pro (2411): Already running"
else
    cd "$PROJECT_ROOT/HC-Proxies/HC-Pro"
    nohup node server.js > "$LOG_DIR/hc-pro.log" 2>&1 &
    echo "HC-Pro (2411): Started (PID: $!)"
fi

# Start HC-Flash (2412) - Gemini Flash for workers
if check_port 2412; then
    echo "HC-Flash (2412): Already running"
else
    cd "$PROJECT_ROOT/HC-Proxies/HC-Flash"
    nohup node server.js > "$LOG_DIR/hc-flash.log" 2>&1 &
    echo "HC-Flash (2412): Started (PID: $!)"
fi

# Start HC-Flash-light (2413) - Gemini Flash Lite for lightweight tasks
if check_port 2413; then
    echo "HC-Flash-light (2413): Already running"
else
    cd "$PROJECT_ROOT/HC-Proxies/HC-Flash-light"
    nohup node server.js > "$LOG_DIR/hc-flash-light.log" 2>&1 &
    echo "HC-Flash-light (2413): Started (PID: $!)"
fi

# Start HC-Open (2414) - OpenRouter with local tools
if check_port 2414; then
    echo "HC-Open (2414): Already running"
else
    cd "$PROJECT_ROOT/HC-Proxies/HC-Open"
    nohup node server.js > "$LOG_DIR/hc-open.log" 2>&1 &
    echo "HC-Open (2414): Started (PID: $!)"
fi

# Start HC-Image (2407) - Image generation
if [ -d "$PROJECT_ROOT/HC-Proxies/HC-Image" ]; then
    if check_port 2407; then
        echo "HC-Image (2407): Already running"
    else
        cd "$PROJECT_ROOT/HC-Proxies/HC-Image"
        nohup node server.js > "$LOG_DIR/hc-image.log" 2>&1 &
        echo "HC-Image (2407): Started (PID: $!)"
    fi
fi

cd "$PROJECT_ROOT"

echo ""
echo "Waiting for proxies to initialize..."
sleep 3

echo ""
echo "=== Health Check ==="

# Health checks
check_health() {
    local port=$1
    local name=$2
    if curl -s "http://localhost:$port/health" > /dev/null 2>&1; then
        echo "$name ($port): OK"
        return 0
    else
        echo "$name ($port): FAILED"
        return 1
    fi
}

check_health 2410 "HC-Opus"
check_health 2411 "HC-Pro"
check_health 2412 "HC-Flash"
check_health 2413 "HC-Flash-light"
check_health 2414 "HC-Open"
[ -d "$PROJECT_ROOT/HC-Proxies/HC-Image" ] && check_health 2407 "HC-Image"

echo ""
echo "Logs: $LOG_DIR/"
echo "Stop: .claude/scripts/stop-proxies.sh"
echo ""
