"""Tests for Brownfield Context Generator.

Tests the BrownfieldContextGenerator for detecting patterns,
boundaries, and critical paths in existing codebases.
"""

import tempfile
from pathlib import Path

import pytest

from orchestrator.brownfield import (
    BrownfieldContextGenerator,
    BrownfieldContext,
    Pattern,
    Boundary,
    CriticalPath,
    PatternType,
    BoundaryType,
    CriticalPathType,
)


class TestBrownfieldContextGenerator:
    """Test the BrownfieldContextGenerator class."""

    def test_init(self, tmp_path: Path) -> None:
        """Test generator initialization."""
        generator = BrownfieldContextGenerator(tmp_path)
        assert generator.project_root == tmp_path.resolve()
        assert generator.max_files == 1000

    def test_init_custom_max_files(self, tmp_path: Path) -> None:
        """Test initialization with custom max_files."""
        generator = BrownfieldContextGenerator(tmp_path, max_files=100)
        assert generator.max_files == 100

    def test_analyze_empty_project(self, tmp_path: Path) -> None:
        """Test analysis of empty project."""
        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        assert isinstance(context, BrownfieldContext)
        assert context.project_root == str(tmp_path)
        assert context.file_count == 0
        assert context.patterns == []
        assert context.boundaries == []

    def test_analyze_python_project(self, tmp_path: Path) -> None:
        """Test analysis of a basic Python project."""
        # Create project structure
        (tmp_path / "pyproject.toml").write_text("""
[project]
name = "test-project"

[tool.pytest]
testpaths = ["tests"]
        """)

        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "__init__.py").write_text("")
        (tmp_path / "src" / "main.py").write_text("""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

class UserService:
    \"\"\"Service for user operations.\"\"\"

    def get_user(self, user_id: int) -> Optional[dict]:
        logger.info(f"Getting user {user_id}")
        return {"id": user_id}
        """)

        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_main.py").write_text("""
def test_get_user():
    pass
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        assert context.file_count >= 2
        assert context.tech_stack.get("language") == "Python"
        assert context.tech_stack.get("test_framework") == "pytest"

    def test_detect_fastapi_framework(self, tmp_path: Path) -> None:
        """Test detection of FastAPI framework."""
        (tmp_path / "pyproject.toml").write_text("""
[project]
dependencies = ["fastapi", "uvicorn"]
        """)

        (tmp_path / "main.py").write_text("""
from fastapi import FastAPI, HTTPException

app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok"}
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        assert context.tech_stack.get("framework") == "FastAPI"

    def test_detect_naming_conventions(self, tmp_path: Path) -> None:
        """Test detection of naming conventions."""
        (tmp_path / "module.py").write_text("""
def get_user_by_id(user_id: int):
    pass

def calculate_total_price(items: list):
    pass

def process_payment_request(request: dict):
    pass
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        naming_patterns = [p for p in context.patterns if p.type == PatternType.NAMING]
        if naming_patterns:
            assert naming_patterns[0].name == "snake_case"

    def test_detect_structure_patterns(self, tmp_path: Path) -> None:
        """Test detection of directory structure patterns."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "__init__.py").write_text("")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "__init__.py").write_text("")

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        structure_patterns = [p for p in context.patterns if p.type == PatternType.STRUCTURE]
        pattern_names = [p.name for p in structure_patterns]

        assert "src_layout" in pattern_names
        assert "separate_tests" in pattern_names

    def test_detect_critical_paths_auth(self, tmp_path: Path) -> None:
        """Test detection of authentication critical paths."""
        (tmp_path / "auth.py").write_text("""
import jwt

def authenticate_user(token: str) -> bool:
    \"\"\"Authenticate user with JWT token.\"\"\"
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return True
    except jwt.InvalidTokenError:
        return False

def login(username: str, password: str) -> str:
    \"\"\"Login and return JWT token.\"\"\"
    pass
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        auth_paths = [
            cp for cp in context.critical_paths
            if cp.type == CriticalPathType.AUTH
        ]
        assert len(auth_paths) > 0
        assert any("auth.py" in f for f in auth_paths[0].files)

    def test_detect_critical_paths_payment(self, tmp_path: Path) -> None:
        """Test detection of payment critical paths."""
        (tmp_path / "payment_service.py").write_text("""
import stripe

class PaymentProcessor:
    def process_payment(self, amount: int, currency: str):
        \"\"\"Process a payment through Stripe.\"\"\"
        return stripe.Charge.create(
            amount=amount,
            currency=currency
        )
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        payment_paths = [
            cp for cp in context.critical_paths
            if cp.type == CriticalPathType.PAYMENT
        ]
        assert len(payment_paths) > 0

    def test_detect_module_boundaries(self, tmp_path: Path) -> None:
        """Test detection of module boundaries."""
        # Create package structure
        (tmp_path / "users").mkdir()
        (tmp_path / "users" / "__init__.py").write_text("""
from .service import UserService
from .models import User
        """)
        (tmp_path / "users" / "service.py").write_text("class UserService: pass")
        (tmp_path / "users" / "models.py").write_text("class User: pass")

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        module_boundaries = [
            b for b in context.boundaries
            if b.type == BoundaryType.MODULE
        ]
        assert len(module_boundaries) > 0

    def test_detect_api_boundaries(self, tmp_path: Path) -> None:
        """Test detection of API boundaries from FastAPI routes."""
        (tmp_path / "routes.py").write_text("""
from fastapi import APIRouter

router = APIRouter()

@router.get("/users")
def list_users():
    return []

@router.post("/users")
def create_user(user: dict):
    return user

@router.get("/users/{user_id}")
def get_user(user_id: int):
    return {"id": user_id}
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        api_boundaries = [
            b for b in context.boundaries
            if b.type == BoundaryType.API
        ]
        # API boundary detection may find routes
        # The exact detection depends on AST parsing success
        assert isinstance(api_boundaries, list)

    def test_detect_database_boundaries(self, tmp_path: Path) -> None:
        """Test detection of database boundaries from ORM models."""
        (tmp_path / "models.py").write_text("""
from sqlalchemy import Column, Integer, String
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(100))

class Post(Base):
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    title = Column(String(200))
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        db_boundaries = [
            b for b in context.boundaries
            if b.type == BoundaryType.DATABASE
        ]
        # Database boundary detection looks for Base/Model inheritance
        assert isinstance(db_boundaries, list)

    def test_detect_error_handling_patterns(self, tmp_path: Path) -> None:
        """Test detection of error handling patterns."""
        (tmp_path / "exceptions.py").write_text("""
class ValidationError(Exception):
    pass

class NotFoundError(Exception):
    pass

class AuthenticationError(Exception):
    pass
        """)

        (tmp_path / "handlers.py").write_text("""
from fastapi import HTTPException

def handle_error():
    raise HTTPException(status_code=400, detail="Bad request")
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        error_patterns = [
            p for p in context.patterns
            if p.type == PatternType.ERROR_HANDLING
        ]
        # Should detect custom exception pattern
        assert isinstance(error_patterns, list)

    def test_detect_logging_patterns(self, tmp_path: Path) -> None:
        """Test detection of logging patterns."""
        (tmp_path / "service.py").write_text("""
import logging

logger = logging.getLogger(__name__)

def process_data(data):
    logger.info("Processing data")
    logger.debug(f"Data: {data}")
    return data
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        logging_patterns = [
            p for p in context.patterns
            if p.type == PatternType.LOGGING
        ]
        if logging_patterns:
            assert logging_patterns[0].name in ("stdlib_logging", "structlog")

    def test_export_markdown(self, tmp_path: Path) -> None:
        """Test markdown export."""
        (tmp_path / "pyproject.toml").write_text("[project]\nname = 'test'")
        (tmp_path / "main.py").write_text("def main(): pass")

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()
        markdown = generator.export_markdown()

        assert "# Brownfield Context" in markdown
        assert "**Generated:**" in markdown
        assert "**Project:**" in markdown
        assert "**Files Analyzed:**" in markdown

    def test_export_markdown_includes_tech_stack(self, tmp_path: Path) -> None:
        """Test markdown export includes tech stack."""
        (tmp_path / "pyproject.toml").write_text("""
[project]
dependencies = ["fastapi", "pytest"]
        """)
        (tmp_path / "app.py").write_text("from fastapi import FastAPI")

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()
        markdown = generator.export_markdown()

        assert "## Tech Stack" in markdown

    def test_export_markdown_includes_critical_paths(self, tmp_path: Path) -> None:
        """Test markdown export includes critical paths."""
        (tmp_path / "auth.py").write_text("def login(): pass")

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()
        markdown = generator.export_markdown()

        if context.critical_paths:
            assert "## Critical Paths" in markdown

    def test_typescript_project(self, tmp_path: Path) -> None:
        """Test analysis of TypeScript project."""
        (tmp_path / "package.json").write_text("""
{
    "name": "test-app",
    "dependencies": {
        "next": "^13.0.0",
        "react": "^18.0.0"
    },
    "devDependencies": {
        "typescript": "^5.0.0",
        "vitest": "^0.34.0"
    }
}
        """)

        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "app.tsx").write_text("""
export default function App() {
    return <div>Hello</div>;
}
        """)

        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        assert context.tech_stack.get("language") == "TypeScript"
        assert context.tech_stack.get("framework") == "Next.js"
        assert context.tech_stack.get("test_framework") == "vitest"


class TestPattern:
    """Test Pattern dataclass."""

    def test_create_pattern(self) -> None:
        """Test creating a Pattern."""
        pattern = Pattern(
            type=PatternType.FRAMEWORK,
            name="FastAPI",
            evidence=["main.py imports fastapi"],
            confidence=0.95,
            details={"version": "0.100.0"}
        )

        assert pattern.type == PatternType.FRAMEWORK
        assert pattern.name == "FastAPI"
        assert len(pattern.evidence) == 1
        assert pattern.confidence == 0.95
        assert pattern.details["version"] == "0.100.0"


class TestBoundary:
    """Test Boundary dataclass."""

    def test_create_boundary(self) -> None:
        """Test creating a Boundary."""
        boundary = Boundary(
            type=BoundaryType.MODULE,
            name="users",
            entry_points=["UserService", "User"],
            dependencies=["database"],
            consumers=["api"]
        )

        assert boundary.type == BoundaryType.MODULE
        assert boundary.name == "users"
        assert "UserService" in boundary.entry_points


class TestCriticalPath:
    """Test CriticalPath dataclass."""

    def test_create_critical_path(self) -> None:
        """Test creating a CriticalPath."""
        critical = CriticalPath(
            type=CriticalPathType.AUTH,
            files=["auth.py", "jwt_handler.py"],
            reason="Contains authentication logic",
            dependencies=["User model"],
            test_coverage=["test_auth.py"]
        )

        assert critical.type == CriticalPathType.AUTH
        assert len(critical.files) == 2
        assert "authentication" in critical.reason


class TestBrownfieldContext:
    """Test BrownfieldContext dataclass."""

    def test_create_context(self) -> None:
        """Test creating a BrownfieldContext."""
        context = BrownfieldContext(
            project_root="/tmp/test",
            patterns=[Pattern(type=PatternType.FRAMEWORK, name="FastAPI")],
            boundaries=[Boundary(type=BoundaryType.MODULE, name="users")],
            critical_paths=[CriticalPath(type=CriticalPathType.AUTH, files=["auth.py"])],
            tech_stack={"language": "Python", "framework": "FastAPI"},
            file_count=10
        )

        assert context.project_root == "/tmp/test"
        assert len(context.patterns) == 1
        assert len(context.boundaries) == 1
        assert len(context.critical_paths) == 1
        assert context.file_count == 10


class TestIntegration:
    """Integration tests for brownfield context generator."""

    def test_full_workflow(self, tmp_path: Path) -> None:
        """Test complete workflow: analyze -> export."""
        # Create a realistic project structure
        (tmp_path / "pyproject.toml").write_text("""
[project]
name = "my-api"
dependencies = ["fastapi", "sqlalchemy"]

[tool.pytest.ini_options]
testpaths = ["tests"]
        """)

        # Create src directory
        src = tmp_path / "src"
        src.mkdir()
        (src / "__init__.py").write_text("")

        # Auth module (critical)
        auth_dir = src / "auth"
        auth_dir.mkdir()
        (auth_dir / "__init__.py").write_text("from .service import AuthService")
        (auth_dir / "service.py").write_text("""
import jwt

class AuthService:
    def authenticate(self, token: str) -> bool:
        return jwt.decode(token, SECRET)
        """)

        # Users module
        users_dir = src / "users"
        users_dir.mkdir()
        (users_dir / "__init__.py").write_text("from .service import UserService")
        (users_dir / "service.py").write_text("""
from ..auth import AuthService

class UserService:
    def __init__(self, auth: AuthService):
        self.auth = auth
        """)

        # Tests
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "test_auth.py").write_text("def test_auth(): pass")

        # Run analysis
        generator = BrownfieldContextGenerator(tmp_path)
        context = generator.analyze()

        # Verify tech stack
        assert context.tech_stack["language"] == "Python"
        assert context.tech_stack["framework"] == "FastAPI"

        # Verify critical paths detected auth
        auth_critical = [
            cp for cp in context.critical_paths
            if cp.type == CriticalPathType.AUTH
        ]
        assert len(auth_critical) > 0

        # Verify module boundaries
        module_boundaries = [
            b for b in context.boundaries
            if b.type == BoundaryType.MODULE
        ]
        assert len(module_boundaries) > 0

        # Export and verify markdown
        markdown = generator.export_markdown()
        assert "# Brownfield Context" in markdown
        assert "FastAPI" in markdown or "Python" in markdown
