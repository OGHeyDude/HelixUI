# /hc-sys - H-Claude System Health Check

Check system health: proxies, disk, project structure.

---

## Usage

```
/hc-sys           # Full health check
/hc-sys --start   # Check + start missing services
```

---

## Execution

Run these checks and display results:

### 1. Proxy Health (2407, 2410-2414)

```bash
echo ""
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║  H-CLAUDE SYSTEM HEALTH CHECK                                ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""

echo "## Proxies"
echo ""

check_proxy() {
    local port=$1
    local name=$2
    local status
    if curl -sf --max-time 2 "http://localhost:$port/health" >/dev/null 2>&1; then
        status="✅ UP"
    elif lsof -ti:$port >/dev/null 2>&1; then
        status="⚠️  LISTENING (no /health)"
    else
        status="❌ DOWN"
    fi
    printf "| %-14s | %-5s | %-25s |\n" "$name" "$port" "$status"
}

echo "| Proxy          | Port  | Status                    |"
echo "|----------------|-------|---------------------------|"
check_proxy 2407 "HC-Image"
check_proxy 2410 "HC-Opus"
check_proxy 2411 "HC-Pro"
check_proxy 2412 "HC-Flash"
check_proxy 2413 "HC-Flash-light"
check_proxy 2414 "HC-Open"
echo ""
```

### 2. Disk Space

```bash
echo "## Disk Space"
echo ""

DISK_USAGE=$(df -h / | tail -1 | awk '{print $5}' | tr -d '%')
DISK_AVAIL=$(df -h / | tail -1 | awk '{print $4}')

if [ "$DISK_USAGE" -lt 70 ]; then
    echo "| Root (/) | $DISK_AVAIL free | ✅ OK ($DISK_USAGE% used) |"
elif [ "$DISK_USAGE" -lt 85 ]; then
    echo "| Root (/) | $DISK_AVAIL free | ⚠️  WARNING ($DISK_USAGE% used) |"
else
    echo "| Root (/) | $DISK_AVAIL free | ❌ CRITICAL ($DISK_USAGE% used) |"
fi
echo ""
```

### 3. Project Structure

```bash
echo "## Project Structure"
echo ""

check_file() {
    local file=$1
    local name=$2
    if [ -f "$file" ]; then
        echo "| $name | ✅ exists |"
    else
        echo "| $name | ❌ missing |"
    fi
}

check_file ".claude/context.yaml" "context.yaml"
check_file ".claude/PM/SSoT/NORTHSTAR.md" "NORTHSTAR.md"
check_file ".claude/PM/SSoT/ROADMAP.yaml" "ROADMAP.yaml"
check_file "CLAUDE.md" "CLAUDE.md"
echo ""
```

### 4. Summary

```bash
# Count issues
PROXY_DOWN=$(for p in 2407 2410 2411 2412 2413 2414; do
    curl -sf --max-time 1 "http://localhost:$p/health" >/dev/null 2>&1 || echo "down"
done | grep -c "down" || true)

echo "## Summary"
echo ""
if [ "$PROXY_DOWN" -eq 0 ] && [ "$DISK_USAGE" -lt 85 ]; then
    echo "✅ **All systems operational**"
else
    [ "$PROXY_DOWN" -gt 0 ] && echo "⚠️  $PROXY_DOWN proxy(s) down - run: .claude/scripts/start-proxies.sh"
    [ "$DISK_USAGE" -ge 85 ] && echo "⚠️  Disk space critical - cleanup needed"
fi
echo ""
```

---

## With --start Flag

If user passes `--start`, also run:

```bash
# Start proxies if any are down
if [ "$PROXY_DOWN" -gt 0 ]; then
    echo "Starting proxies..."
    .claude/scripts/start-proxies.sh
fi

```

---

## Output Format

Display results as a formatted report. No files written.

This is a read-only diagnostic command.
