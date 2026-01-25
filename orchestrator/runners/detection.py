from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional
import json
import logging

logger = logging.getLogger(__name__)


class Language(Enum):
    PYTHON = "python"
    TYPESCRIPT = "typescript"
    JAVASCRIPT = "javascript"
    UNKNOWN = "unknown"


class RunnerType(Enum):
    PYTEST = "pytest"
    VITEST = "vitest"
    JEST = "jest"
    MOCHA = "mocha"
    UNKNOWN = "unknown"


@dataclass
class LanguageInfo:
    """Result of language detection."""
    language: Language
    runner_hint: RunnerType
    confidence: float  # 0.0 to 1.0
    source: str  # How we detected (extension, package.json, config file)


def detect_from_extension(file_path: str) -> Optional[LanguageInfo]:
    """Detect language from file extension."""
    ext = Path(file_path).suffix.lower()
    extension_map = {
        ".py": (Language.PYTHON, RunnerType.PYTEST, 0.9),
        ".ts": (Language.TYPESCRIPT, RunnerType.VITEST, 0.7),
        ".tsx": (Language.TYPESCRIPT, RunnerType.VITEST, 0.7),
        ".js": (Language.JAVASCRIPT, RunnerType.VITEST, 0.7),
        ".jsx": (Language.JAVASCRIPT, RunnerType.VITEST, 0.7),
    }
    if ext in extension_map:
        lang, runner, conf = extension_map[ext]
        return LanguageInfo(lang, runner, conf, f"extension:{ext}")
    return None


def detect_from_package_json(project_root: Path) -> Optional[LanguageInfo]:
    """Detect runner from package.json scripts.test."""
    pkg_path = project_root / "package.json"
    if not pkg_path.exists():
        return None
    
    try:
        pkg = json.loads(pkg_path.read_text())
        test_script = pkg.get("scripts", {}).get("test", "")
        
        if "vitest" in test_script:
            return LanguageInfo(Language.TYPESCRIPT, RunnerType.VITEST, 0.95, "package.json:scripts.test:vitest")
        if "jest" in test_script:
            return LanguageInfo(Language.TYPESCRIPT, RunnerType.JEST, 0.95, "package.json:scripts.test:jest")
        if "mocha" in test_script:
            return LanguageInfo(Language.JAVASCRIPT, RunnerType.MOCHA, 0.95, "package.json:scripts.test:mocha")
    except Exception as e:
        logger.warning(f"Error reading package.json: {e}")
    return None


def detect_from_config_files(project_root: Path) -> Optional[LanguageInfo]:
    """Detect runner from config files."""
    # Check vitest
    if (project_root / "vitest.config.ts").exists() or (project_root / "vitest.config.js").exists():
        return LanguageInfo(Language.TYPESCRIPT, RunnerType.VITEST, 0.9, "config:vitest.config")
    # Check jest
    if (project_root / "jest.config.js").exists() or (project_root / "jest.config.ts").exists():
        return LanguageInfo(Language.TYPESCRIPT, RunnerType.JEST, 0.9, "config:jest.config")
    # Check mocha
    for name in project_root.glob(".mocharc*"):
        return LanguageInfo(Language.JAVASCRIPT, RunnerType.MOCHA, 0.9, "config:.mocharc")
    return None


def detect_language(file_path: str, project_root: Optional[Path] = None) -> LanguageInfo:
    """Detect language and runner for a file.
    
    Detection order:
    1. File extension (fast, usually sufficient)
    2. package.json scripts.test (for JS/TS projects)
    3. Config files (vitest.config.ts, jest.config.js, etc.)
    4. Default: vitest for JS/TS, pytest for Python
    """
    # Try extension first
    ext_result = detect_from_extension(file_path)
    if ext_result and ext_result.language == Language.PYTHON:
        return ext_result  # Python is unambiguous
    
    # For JS/TS, check project config
    if project_root:
        pkg_result = detect_from_package_json(project_root)
        if pkg_result:
            return pkg_result
        
        config_result = detect_from_config_files(project_root)
        if config_result:
            return config_result
    
    # Return extension result or unknown
    if ext_result:
        return ext_result
    
    return LanguageInfo(Language.UNKNOWN, RunnerType.UNKNOWN, 0.0, "no_detection")
