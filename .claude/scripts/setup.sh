#!/bin/bash
# H-Claude Setup Script
# Run this once after cloning the template

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$PROJECT_ROOT"
echo "=== H-Claude Setup ==="
echo ""

# Check Node.js
if ! command -v node &> /dev/null; then
    echo "ERROR: Node.js is required but not installed."
    echo "Install from: https://nodejs.org/"
    exit 1
fi

echo "Node.js: $(node --version)"

# Check Claude CLI
if ! command -v claude &> /dev/null; then
    echo "WARNING: Claude CLI not found. Install from: https://claude.ai/code"
else
    echo "Claude CLI: Found"
fi

echo ""

# Install proxy dependencies
echo "Installing proxy dependencies..."
for dir in HC-Proxies/HC-Flash HC-Proxies/HC-Flash-light HC-Proxies/HC-Pro HC-Proxies/HC-Opus HC-Proxies/HC-Open HC-Proxies/HC-Image; do
    if [ -d "$dir" ]; then
        echo "  $dir..."
        (cd "$dir" && npm install --silent 2>/dev/null || npm install)
    fi
done

echo ""

# Copy .env.example files if .env doesn't exist
echo "Checking .env files..."
for dir in HC-Proxies/HC-Flash HC-Proxies/HC-Flash-light HC-Proxies/HC-Pro HC-Proxies/HC-Opus HC-Proxies/HC-Open HC-Proxies/HC-Image; do
    if [ -f "$dir/.env.example" ] && [ ! -f "$dir/.env" ]; then
        cp "$dir/.env.example" "$dir/.env"
        echo "  Created $dir/.env (needs API key)"
    elif [ -f "$dir/.env" ]; then
        echo "  $dir/.env exists"
    fi
done

echo ""

# Get script directory and project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
CLAUDE_DIR="$PROJECT_ROOT/.claude"

echo ""

# Install global commands to ~/.claude/commands/
echo "Installing global commands..."
mkdir -p "$HOME/.claude/commands"
if [ -d "$CLAUDE_DIR/commands/global-commands" ]; then
    for cmd in "$CLAUDE_DIR/commands/global-commands"/*.md; do
        if [ -f "$cmd" ]; then
            cmdname=$(basename "$cmd")
            cp "$cmd" "$HOME/.claude/commands/$cmdname"
            echo "  Installed: /$cmdname"
        fi
    done
fi

# Create symlink to H-Claude template (for /hc-init to find it)
if [ ! -e "$HOME/.claude/H-Claude" ]; then
    ln -sf "$PROJECT_ROOT" "$HOME/.claude/H-Claude"
    echo "  Linked: ~/.claude/H-Claude -> $PROJECT_ROOT"
elif [ -L "$HOME/.claude/H-Claude" ]; then
    echo "  ~/.claude/H-Claude symlink exists"
else
    echo "  WARNING: ~/.claude/H-Claude exists but is not a symlink"
fi

echo ""
echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "  1. Edit HC-Proxies/HC-Flash/.env - add GOOGLE_AI_API_KEY"
echo "  2. Edit HC-Proxies/HC-Pro/.env - add GOOGLE_AI_API_KEY"
echo "  3. Run: .claude/scripts/start-proxies.sh"
echo "  4. Run: claude"
echo ""
