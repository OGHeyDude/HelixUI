"""Comprehensive tests for orchestrator/config.py and orchestrator/models.py.

Tests cover:
- ModelConfig dataclass behavior
- DEFAULT_PORTS values and structure
- get_proxy_config() with valid/invalid inputs
- Environment variable overrides
- Port range validation
- TaskModel validation and fields
- QueueModel validation (uniqueness, dependencies, cycles)
- TaskStatus enum values
- Model serialization/deserialization
"""

import os
import pytest
from unittest.mock import patch

from orchestrator.config import (
    ConfigError,
    ModelConfig,
    DEFAULT_PORTS,
    ENV_VARS,
    PROXIES,
    get_proxy_config,
)
from orchestrator.models import (
    TaskStatus,
    TaskModel,
    QueueModel,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def clean_env():
    """Ensure env vars are clean before and after each test."""
    # Store original values
    original = {var: os.environ.get(var) for var in ENV_VARS.values()}

    # Clear env vars
    for var in ENV_VARS.values():
        if var in os.environ:
            del os.environ[var]

    yield

    # Restore original values
    for var, value in original.items():
        if value is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = value


@pytest.fixture
def valid_task_data():
    """Minimal valid task data."""
    return {
        "id": "task-001",
        "status": "open",
        "priority": 1,
        "description": "Test task",
        "northstar_goal": "Goal 1",
    }


@pytest.fixture
def valid_task(valid_task_data):
    """A valid TaskModel instance."""
    return TaskModel(**valid_task_data)


# =============================================================================
# config.py: ModelConfig Tests
# =============================================================================


class TestModelConfig:
    """Tests for ModelConfig dataclass."""

    def test_create_model_config(self):
        """ModelConfig can be instantiated with required fields."""
        config = ModelConfig(port=8080, base_url="http://localhost:8080", name="test")
        assert config.port == 8080
        assert config.base_url == "http://localhost:8080"
        assert config.name == "test"

    def test_model_config_immutability_is_not_enforced(self):
        """ModelConfig is a regular dataclass, not frozen - attributes can be modified."""
        config = ModelConfig(port=8080, base_url="http://localhost:8080", name="test")
        # Dataclass is mutable by default
        config.port = 9000
        assert config.port == 9000

    def test_model_config_equality(self):
        """Two ModelConfigs with same values are equal."""
        config1 = ModelConfig(port=8080, base_url="http://localhost:8080", name="test")
        config2 = ModelConfig(port=8080, base_url="http://localhost:8080", name="test")
        assert config1 == config2

    def test_model_config_inequality(self):
        """ModelConfigs with different values are not equal."""
        config1 = ModelConfig(port=8080, base_url="http://localhost:8080", name="test")
        config2 = ModelConfig(port=9090, base_url="http://localhost:9090", name="test")
        assert config1 != config2


# =============================================================================
# config.py: DEFAULT_PORTS Tests
# =============================================================================


class TestDefaultPorts:
    """Tests for DEFAULT_PORTS constant."""

    def test_image_port(self):
        """Image model uses port 2407."""
        assert DEFAULT_PORTS["image"] == 2407

    def test_opus_port(self):
        """Opus model uses port 2410."""
        assert DEFAULT_PORTS["opus"] == 2410

    def test_pro_port(self):
        """Pro model uses port 2411."""
        assert DEFAULT_PORTS["pro"] == 2411

    def test_flash_port(self):
        """Flash model uses port 2412."""
        assert DEFAULT_PORTS["flash"] == 2412

    def test_flash_light_port(self):
        """Flash-light model uses port 2413."""
        assert DEFAULT_PORTS["flash_light"] == 2413

    def test_open_port(self):
        """Open model uses port 2414."""
        assert DEFAULT_PORTS["open"] == 2414

    def test_all_models_present(self):
        """DEFAULT_PORTS contains all 6 proxy ports."""
        assert set(DEFAULT_PORTS.keys()) == {
            "image", "opus", "pro", "flash", "flash_light", "open"
        }

    def test_ports_are_unique(self):
        """All default ports are distinct."""
        ports = list(DEFAULT_PORTS.values())
        assert len(ports) == len(set(ports))

    def test_ports_are_in_valid_range(self):
        """All default ports are in valid TCP range."""
        for port in DEFAULT_PORTS.values():
            assert 1 <= port <= 65535


# =============================================================================
# config.py: ENV_VARS Tests
# =============================================================================


class TestEnvVars:
    """Tests for ENV_VARS mapping."""

    def test_image_env_var(self):
        """Image model env var is HC_IMAGE_PORT."""
        assert ENV_VARS["image"] == "HC_IMAGE_PORT"

    def test_opus_env_var(self):
        """Opus model env var is HC_OPUS_PORT."""
        assert ENV_VARS["opus"] == "HC_OPUS_PORT"

    def test_pro_env_var(self):
        """Pro model env var is HC_PRO_PORT."""
        assert ENV_VARS["pro"] == "HC_PRO_PORT"

    def test_flash_env_var(self):
        """Flash model env var is HC_FLASH_PORT."""
        assert ENV_VARS["flash"] == "HC_FLASH_PORT"

    def test_flash_light_env_var(self):
        """Flash-light model env var is HC_FLASH_LIGHT_PORT."""
        assert ENV_VARS["flash_light"] == "HC_FLASH_LIGHT_PORT"

    def test_open_env_var(self):
        """Open model env var is HC_OPEN_PORT."""
        assert ENV_VARS["open"] == "HC_OPEN_PORT"

    def test_env_vars_match_default_ports_keys(self):
        """ENV_VARS has same keys as DEFAULT_PORTS."""
        assert set(ENV_VARS.keys()) == set(DEFAULT_PORTS.keys())


# =============================================================================
# config.py: PROXIES Static Dict Tests
# =============================================================================


class TestProxiesDict:
    """Tests for statically generated PROXIES dict."""

    def test_proxies_contains_all_models(self):
        """PROXIES dict has all six models."""
        assert set(PROXIES.keys()) == {
            "image", "opus", "pro", "flash", "flash_light", "open"
        }

    def test_proxies_image_config(self):
        """Image proxy has correct default config."""
        image = PROXIES["image"]
        assert image.port == 2407
        assert image.base_url == "http://localhost:2407"
        assert image.name == "image"

    def test_proxies_opus_config(self):
        """Opus proxy has correct default config."""
        opus = PROXIES["opus"]
        assert opus.port == 2410
        assert opus.base_url == "http://localhost:2410"
        assert opus.name == "opus"

    def test_proxies_pro_config(self):
        """Pro proxy has correct default config."""
        pro = PROXIES["pro"]
        assert pro.port == 2411
        assert pro.base_url == "http://localhost:2411"
        assert pro.name == "pro"

    def test_proxies_flash_config(self):
        """Flash proxy has correct default config."""
        flash = PROXIES["flash"]
        assert flash.port == 2412
        assert flash.base_url == "http://localhost:2412"
        assert flash.name == "flash"

    def test_proxies_flash_light_config(self):
        """Flash-light proxy has correct default config."""
        flash_light = PROXIES["flash_light"]
        assert flash_light.port == 2413
        assert flash_light.base_url == "http://localhost:2413"
        assert flash_light.name == "flash_light"

    def test_proxies_open_config(self):
        """Open proxy has correct default config."""
        open_proxy = PROXIES["open"]
        assert open_proxy.port == 2414
        assert open_proxy.base_url == "http://localhost:2414"
        assert open_proxy.name == "open"


# =============================================================================
# config.py: get_proxy_config() Tests
# =============================================================================


class TestGetProxyConfig:
    """Tests for get_proxy_config() function."""

    def test_get_flash_config_default(self, clean_env):
        """get_proxy_config returns correct default for flash."""
        config = get_proxy_config("flash")
        assert config.port == 2412
        assert config.base_url == "http://localhost:2412"
        assert config.name == "flash"

    def test_get_pro_config_default(self, clean_env):
        """get_proxy_config returns correct default for pro."""
        config = get_proxy_config("pro")
        assert config.port == 2411
        assert config.base_url == "http://localhost:2411"
        assert config.name == "pro"

    def test_get_opus_config_default(self, clean_env):
        """get_proxy_config returns correct default for opus."""
        config = get_proxy_config("opus")
        assert config.port == 2410
        assert config.base_url == "http://localhost:2410"
        assert config.name == "opus"

    def test_get_image_config_default(self, clean_env):
        """get_proxy_config returns correct default for image."""
        config = get_proxy_config("image")
        assert config.port == 2407
        assert config.base_url == "http://localhost:2407"
        assert config.name == "image"

    def test_get_flash_light_config_default(self, clean_env):
        """get_proxy_config returns correct default for flash_light."""
        config = get_proxy_config("flash_light")
        assert config.port == 2413
        assert config.base_url == "http://localhost:2413"
        assert config.name == "flash_light"

    def test_get_open_config_default(self, clean_env):
        """get_proxy_config returns correct default for open."""
        config = get_proxy_config("open")
        assert config.port == 2414
        assert config.base_url == "http://localhost:2414"
        assert config.name == "open"

    def test_invalid_model_raises_config_error(self, clean_env):
        """Unknown model name raises ConfigError."""
        with pytest.raises(ConfigError) as exc_info:
            get_proxy_config("unknown")
        assert "Unknown model: 'unknown'" in str(exc_info.value)
        assert "Valid:" in str(exc_info.value)

    def test_empty_model_name_raises_config_error(self, clean_env):
        """Empty string model name raises ConfigError."""
        with pytest.raises(ConfigError):
            get_proxy_config("")

    def test_none_like_model_name_raises_config_error(self, clean_env):
        """Model name 'None' (string) raises ConfigError."""
        with pytest.raises(ConfigError):
            get_proxy_config("None")

    def test_case_sensitive_model_name(self, clean_env):
        """Model names are case-sensitive - uppercase fails."""
        with pytest.raises(ConfigError):
            get_proxy_config("FLASH")
        with pytest.raises(ConfigError):
            get_proxy_config("Flash")

    def test_returns_new_model_config_each_call(self, clean_env):
        """Each call returns a new ModelConfig instance."""
        config1 = get_proxy_config("flash")
        config2 = get_proxy_config("flash")
        assert config1 == config2  # Equal values
        assert config1 is not config2  # Different instances


# =============================================================================
# config.py: Environment Variable Override Tests
# =============================================================================


class TestEnvOverrides:
    """Tests for environment variable port overrides."""

    def test_flash_env_override(self, clean_env):
        """HC_FLASH_PORT overrides flash default."""
        os.environ["HC_FLASH_PORT"] = "9000"
        config = get_proxy_config("flash")
        assert config.port == 9000
        assert config.base_url == "http://localhost:9000"

    def test_pro_env_override(self, clean_env):
        """HC_PRO_PORT overrides pro default."""
        os.environ["HC_PRO_PORT"] = "8500"
        config = get_proxy_config("pro")
        assert config.port == 8500
        assert config.base_url == "http://localhost:8500"

    def test_opus_env_override(self, clean_env):
        """HC_OPUS_PORT overrides opus default."""
        os.environ["HC_OPUS_PORT"] = "7777"
        config = get_proxy_config("opus")
        assert config.port == 7777
        assert config.base_url == "http://localhost:7777"

    def test_env_override_does_not_affect_other_models(self, clean_env):
        """Overriding one model doesn't affect others."""
        os.environ["HC_FLASH_PORT"] = "9999"
        flash = get_proxy_config("flash")
        pro = get_proxy_config("pro")
        opus = get_proxy_config("opus")

        assert flash.port == 9999
        assert pro.port == 2411  # Unchanged
        assert opus.port == 2410  # Unchanged

    def test_non_integer_env_raises_config_error(self, clean_env):
        """Non-integer port in env var raises ConfigError."""
        os.environ["HC_FLASH_PORT"] = "not_a_number"
        with pytest.raises(ConfigError) as exc_info:
            get_proxy_config("flash")
        assert "Invalid port in HC_FLASH_PORT" in str(exc_info.value)
        assert "'not_a_number'" in str(exc_info.value)
        assert "Must be an integer" in str(exc_info.value)

    def test_float_env_raises_config_error(self, clean_env):
        """Float-like string in env var raises ConfigError."""
        os.environ["HC_PRO_PORT"] = "8080.5"
        with pytest.raises(ConfigError):
            get_proxy_config("pro")

    def test_empty_env_var_raises_config_error(self, clean_env):
        """Empty string in env var raises ConfigError."""
        os.environ["HC_OPUS_PORT"] = ""
        with pytest.raises(ConfigError):
            get_proxy_config("opus")

    def test_whitespace_env_var_raises_config_error(self, clean_env):
        """Whitespace-only env var raises ConfigError."""
        os.environ["HC_FLASH_PORT"] = "   "
        with pytest.raises(ConfigError):
            get_proxy_config("flash")

    def test_negative_number_env_var_raises_config_error(self, clean_env):
        """Negative port in env var raises ConfigError (out of range)."""
        os.environ["HC_FLASH_PORT"] = "-1"
        with pytest.raises(ConfigError) as exc_info:
            get_proxy_config("flash")
        assert "Must be in range 1-65535" in str(exc_info.value)


# =============================================================================
# config.py: Port Range Validation Tests
# =============================================================================


class TestPortRangeValidation:
    """Tests for port range validation (1-65535)."""

    def test_port_zero_rejected(self, clean_env):
        """Port 0 is rejected."""
        os.environ["HC_FLASH_PORT"] = "0"
        with pytest.raises(ConfigError) as exc_info:
            get_proxy_config("flash")
        assert "Must be in range 1-65535" in str(exc_info.value)

    def test_port_one_accepted(self, clean_env):
        """Port 1 (minimum) is accepted."""
        os.environ["HC_FLASH_PORT"] = "1"
        config = get_proxy_config("flash")
        assert config.port == 1

    def test_port_65535_accepted(self, clean_env):
        """Port 65535 (maximum) is accepted."""
        os.environ["HC_PRO_PORT"] = "65535"
        config = get_proxy_config("pro")
        assert config.port == 65535

    def test_port_65536_rejected(self, clean_env):
        """Port 65536 is rejected (too high)."""
        os.environ["HC_OPUS_PORT"] = "65536"
        with pytest.raises(ConfigError) as exc_info:
            get_proxy_config("opus")
        assert "Must be in range 1-65535" in str(exc_info.value)

    def test_very_large_port_rejected(self, clean_env):
        """Very large port number is rejected."""
        os.environ["HC_FLASH_PORT"] = "999999999"
        with pytest.raises(ConfigError):
            get_proxy_config("flash")

    def test_negative_port_rejected(self, clean_env):
        """Negative port is rejected."""
        os.environ["HC_FLASH_PORT"] = "-100"
        with pytest.raises(ConfigError):
            get_proxy_config("flash")

    def test_common_port_8080_accepted(self, clean_env):
        """Common port 8080 is accepted."""
        os.environ["HC_FLASH_PORT"] = "8080"
        config = get_proxy_config("flash")
        assert config.port == 8080


# =============================================================================
# models.py: TaskStatus Enum Tests
# =============================================================================


class TestTaskStatus:
    """Tests for TaskStatus enum."""

    def test_open_status(self):
        """OPEN status has value 'open'."""
        assert TaskStatus.OPEN == "open"
        assert TaskStatus.OPEN.value == "open"

    def test_in_progress_status(self):
        """IN_PROGRESS status has value 'in_progress'."""
        assert TaskStatus.IN_PROGRESS == "in_progress"
        assert TaskStatus.IN_PROGRESS.value == "in_progress"

    def test_review_status(self):
        """REVIEW status has value 'review'."""
        assert TaskStatus.REVIEW == "review"
        assert TaskStatus.REVIEW.value == "review"

    def test_complete_status(self):
        """COMPLETE status has value 'complete'."""
        assert TaskStatus.COMPLETE == "complete"
        assert TaskStatus.COMPLETE.value == "complete"

    def test_blocked_status(self):
        """BLOCKED status has value 'blocked'."""
        assert TaskStatus.BLOCKED == "blocked"
        assert TaskStatus.BLOCKED.value == "blocked"

    def test_cancelled_status(self):
        """CANCELLED status has value 'cancelled'."""
        assert TaskStatus.CANCELLED == "cancelled"
        assert TaskStatus.CANCELLED.value == "cancelled"

    def test_pending_replan_status(self):
        """PENDING_REPLAN status has value 'pending_replan'."""
        assert TaskStatus.PENDING_REPLAN == "pending_replan"
        assert TaskStatus.PENDING_REPLAN.value == "pending_replan"

    def test_pending_parent_status(self):
        """PENDING_PARENT status has value 'pending_parent'."""
        assert TaskStatus.PENDING_PARENT == "pending_parent"
        assert TaskStatus.PENDING_PARENT.value == "pending_parent"

    def test_all_statuses_count(self):
        """TaskStatus has exactly 8 members."""
        assert len(TaskStatus) == 8

    def test_status_is_string_subclass(self):
        """TaskStatus inherits from str."""
        assert isinstance(TaskStatus.OPEN, str)
        assert "open" == TaskStatus.OPEN

    def test_status_string_comparison(self):
        """TaskStatus can be compared to strings."""
        assert TaskStatus.OPEN == "open"
        assert "complete" == TaskStatus.COMPLETE

    def test_status_from_value(self):
        """TaskStatus can be constructed from string value."""
        assert TaskStatus("open") == TaskStatus.OPEN
        assert TaskStatus("blocked") == TaskStatus.BLOCKED


# =============================================================================
# models.py: TaskModel Validation Tests
# =============================================================================


class TestTaskModel:
    """Tests for TaskModel pydantic model."""

    def test_create_minimal_task(self, valid_task_data):
        """TaskModel can be created with minimal required fields."""
        task = TaskModel(**valid_task_data)
        assert task.id == "task-001"
        assert task.status == TaskStatus.OPEN
        assert task.priority == 1
        assert task.description == "Test task"
        assert task.northstar_goal == "Goal 1"

    def test_default_dependencies_is_empty_list(self, valid_task_data):
        """Dependencies defaults to empty list."""
        task = TaskModel(**valid_task_data)
        assert task.dependencies == []
        assert isinstance(task.dependencies, list)

    def test_default_success_definition_is_empty(self, valid_task_data):
        """success_definition defaults to empty string."""
        task = TaskModel(**valid_task_data)
        assert task.success_definition == ""

    def test_default_files_is_empty_list(self, valid_task_data):
        """files defaults to empty list."""
        task = TaskModel(**valid_task_data)
        assert task.files == []

    def test_default_source_file_is_none(self, valid_task_data):
        """source_file defaults to None."""
        task = TaskModel(**valid_task_data)
        assert task.source_file is None

    def test_default_source_hash_is_none(self, valid_task_data):
        """source_hash defaults to None."""
        task = TaskModel(**valid_task_data)
        assert task.source_hash is None

    def test_task_with_all_fields(self):
        """TaskModel with all fields populated."""
        task = TaskModel(
            id="task-full",
            status=TaskStatus.IN_PROGRESS,
            priority=5,
            description="Full task",
            northstar_goal="Main Goal",
            dependencies=["dep-1", "dep-2"],
            success_definition="Tests pass",
            files=["src/main.py", "tests/test_main.py"],
            source_file=".claude/PM/SSoT/UserStories/us-001.md",
            source_hash="abc123def456",
        )
        assert task.id == "task-full"
        assert task.status == TaskStatus.IN_PROGRESS
        assert task.priority == 5
        assert task.dependencies == ["dep-1", "dep-2"]
        assert task.success_definition == "Tests pass"
        assert task.files == ["src/main.py", "tests/test_main.py"]
        assert task.source_file == ".claude/PM/SSoT/UserStories/us-001.md"
        assert task.source_hash == "abc123def456"

    def test_missing_id_raises_error(self):
        """Missing id field raises ValidationError."""
        from pydantic import ValidationError
        with pytest.raises(ValidationError) as exc_info:
            TaskModel(
                status="open",
                priority=1,
                description="Test",
                northstar_goal="Goal",
            )
        assert "id" in str(exc_info.value)

    def test_missing_status_raises_error(self):
        """Missing status field raises ValidationError."""
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            TaskModel(
                id="task-1",
                priority=1,
                description="Test",
                northstar_goal="Goal",
            )

    def test_missing_northstar_goal_raises_error(self):
        """Missing northstar_goal raises ValidationError (DNA traceability)."""
        from pydantic import ValidationError
        with pytest.raises(ValidationError) as exc_info:
            TaskModel(
                id="task-1",
                status="open",
                priority=1,
                description="Test",
            )
        assert "northstar_goal" in str(exc_info.value)

    def test_invalid_status_raises_error(self):
        """Invalid status value raises ValidationError."""
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            TaskModel(
                id="task-1",
                status="invalid_status",
                priority=1,
                description="Test",
                northstar_goal="Goal",
            )

    def test_status_accepts_string_value(self, valid_task_data):
        """Status can be provided as string."""
        valid_task_data["status"] = "in_progress"
        task = TaskModel(**valid_task_data)
        assert task.status == TaskStatus.IN_PROGRESS

    def test_status_accepts_enum_value(self, valid_task_data):
        """Status can be provided as enum."""
        valid_task_data["status"] = TaskStatus.BLOCKED
        task = TaskModel(**valid_task_data)
        assert task.status == TaskStatus.BLOCKED


# =============================================================================
# models.py: TaskModel Serialization Tests
# =============================================================================


class TestTaskModelSerialization:
    """Tests for TaskModel serialization/deserialization."""

    def test_model_dump_returns_dict(self, valid_task):
        """model_dump returns dictionary."""
        data = valid_task.model_dump()
        assert isinstance(data, dict)
        assert data["id"] == "task-001"
        assert data["status"] == "open"

    def test_model_dump_json_returns_string(self, valid_task):
        """model_dump_json returns JSON string."""
        json_str = valid_task.model_dump_json()
        assert isinstance(json_str, str)
        assert "task-001" in json_str

    def test_roundtrip_dict(self, valid_task):
        """Task survives dict roundtrip."""
        data = valid_task.model_dump()
        restored = TaskModel(**data)
        assert restored == valid_task

    def test_roundtrip_json(self, valid_task):
        """Task survives JSON roundtrip."""
        json_str = valid_task.model_dump_json()
        restored = TaskModel.model_validate_json(json_str)
        assert restored == valid_task

    def test_model_validate_from_dict(self, valid_task_data):
        """model_validate creates TaskModel from dict."""
        task = TaskModel.model_validate(valid_task_data)
        assert task.id == "task-001"

    def test_serialized_status_is_string(self, valid_task):
        """Serialized status is string, not enum."""
        data = valid_task.model_dump()
        assert data["status"] == "open"
        assert isinstance(data["status"], str)


# =============================================================================
# models.py: QueueModel Basic Tests
# =============================================================================


class TestQueueModel:
    """Tests for QueueModel pydantic model."""

    def test_create_empty_queue(self):
        """QueueModel can be created with no tasks."""
        queue = QueueModel(tasks=[])
        assert queue.tasks == []

    def test_create_queue_with_default_tasks(self):
        """QueueModel tasks defaults to empty list."""
        queue = QueueModel()
        assert queue.tasks == []

    def test_create_queue_with_single_task(self, valid_task_data):
        """QueueModel with single task."""
        queue = QueueModel(tasks=[TaskModel(**valid_task_data)])
        assert len(queue.tasks) == 1
        assert queue.tasks[0].id == "task-001"

    def test_create_queue_with_multiple_tasks(self, valid_task_data):
        """QueueModel with multiple tasks."""
        task1 = TaskModel(**valid_task_data)
        task2 = TaskModel(**{**valid_task_data, "id": "task-002"})
        task3 = TaskModel(**{**valid_task_data, "id": "task-003"})

        queue = QueueModel(tasks=[task1, task2, task3])
        assert len(queue.tasks) == 3

    def test_queue_accepts_dict_tasks(self, valid_task_data):
        """QueueModel accepts tasks as dicts (pydantic coerces)."""
        queue = QueueModel(tasks=[valid_task_data])
        assert len(queue.tasks) == 1
        assert isinstance(queue.tasks[0], TaskModel)


# =============================================================================
# models.py: QueueModel Unique ID Validation Tests
# =============================================================================


class TestQueueModelUniqueIds:
    """Tests for QueueModel unique task ID validation."""

    def test_duplicate_ids_raise_error(self, valid_task_data):
        """Duplicate task IDs raise ValidationError."""
        from pydantic import ValidationError

        task1 = valid_task_data.copy()
        task2 = valid_task_data.copy()  # Same ID

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task1, task2])
        assert "Duplicate task ID: task-001" in str(exc_info.value)

    def test_unique_ids_accepted(self, valid_task_data):
        """Tasks with unique IDs are accepted."""
        task1 = {**valid_task_data, "id": "task-001"}
        task2 = {**valid_task_data, "id": "task-002"}
        task3 = {**valid_task_data, "id": "task-003"}

        queue = QueueModel(tasks=[task1, task2, task3])
        assert len(queue.tasks) == 3

    def test_similar_ids_are_unique(self, valid_task_data):
        """Similar but different IDs are allowed."""
        task1 = {**valid_task_data, "id": "task-1"}
        task2 = {**valid_task_data, "id": "task-01"}
        task3 = {**valid_task_data, "id": "task_1"}

        queue = QueueModel(tasks=[task1, task2, task3])
        assert len(queue.tasks) == 3


# =============================================================================
# models.py: QueueModel Dependency Validation Tests
# =============================================================================


class TestQueueModelDependencies:
    """Tests for QueueModel dependency validation."""

    def test_valid_dependency_reference(self, valid_task_data):
        """Tasks can depend on other tasks in the queue."""
        task1 = {**valid_task_data, "id": "task-001", "dependencies": []}
        task2 = {**valid_task_data, "id": "task-002", "dependencies": ["task-001"]}

        queue = QueueModel(tasks=[task1, task2])
        assert queue.tasks[1].dependencies == ["task-001"]

    def test_orphan_dependency_raises_error(self, valid_task_data):
        """Dependency on non-existent task raises error."""
        from pydantic import ValidationError

        task = {**valid_task_data, "dependencies": ["non-existent-task"]}

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task])
        assert "depends on non-existent task" in str(exc_info.value)
        assert "non-existent-task" in str(exc_info.value)

    def test_multiple_valid_dependencies(self, valid_task_data):
        """Task can have multiple valid dependencies."""
        task1 = {**valid_task_data, "id": "task-001"}
        task2 = {**valid_task_data, "id": "task-002"}
        task3 = {
            **valid_task_data,
            "id": "task-003",
            "dependencies": ["task-001", "task-002"],
        }

        queue = QueueModel(tasks=[task1, task2, task3])
        assert queue.tasks[2].dependencies == ["task-001", "task-002"]

    def test_partial_invalid_dependencies(self, valid_task_data):
        """One invalid dependency in list fails validation."""
        from pydantic import ValidationError

        task1 = {**valid_task_data, "id": "task-001"}
        task2 = {
            **valid_task_data,
            "id": "task-002",
            "dependencies": ["task-001", "ghost-task"],  # ghost-task doesn't exist
        }

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task1, task2])
        assert "ghost-task" in str(exc_info.value)

    def test_self_dependency_causes_circular_error(self, valid_task_data):
        """Task depending on itself causes circular dependency error."""
        from pydantic import ValidationError

        task = {**valid_task_data, "dependencies": ["task-001"]}  # Depends on self

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task])
        assert "Circular dependency" in str(exc_info.value)


# =============================================================================
# models.py: QueueModel Circular Dependency Tests
# =============================================================================


class TestQueueModelCircularDependencies:
    """Tests for QueueModel circular dependency detection."""

    def test_direct_circular_dependency(self, valid_task_data):
        """Direct circular dependency (A->B->A) is detected."""
        from pydantic import ValidationError

        task1 = {**valid_task_data, "id": "task-001", "dependencies": ["task-002"]}
        task2 = {**valid_task_data, "id": "task-002", "dependencies": ["task-001"]}

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task1, task2])
        assert "Circular dependency" in str(exc_info.value)

    def test_indirect_circular_dependency(self, valid_task_data):
        """Indirect circular dependency (A->B->C->A) is detected."""
        from pydantic import ValidationError

        task1 = {**valid_task_data, "id": "task-001", "dependencies": ["task-003"]}
        task2 = {**valid_task_data, "id": "task-002", "dependencies": ["task-001"]}
        task3 = {**valid_task_data, "id": "task-003", "dependencies": ["task-002"]}

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task1, task2, task3])
        assert "Circular dependency" in str(exc_info.value)

    def test_long_chain_no_cycle(self, valid_task_data):
        """Long dependency chain without cycle is valid."""
        tasks = []
        for i in range(10):
            deps = [f"task-{i-1:03d}"] if i > 0 else []
            tasks.append({
                **valid_task_data,
                "id": f"task-{i:03d}",
                "dependencies": deps,
            })

        queue = QueueModel(tasks=tasks)
        assert len(queue.tasks) == 10

    def test_complex_dag_is_valid(self, valid_task_data):
        """Complex directed acyclic graph is valid."""
        # Diamond pattern: A->B, A->C, B->D, C->D
        task_a = {**valid_task_data, "id": "A", "dependencies": []}
        task_b = {**valid_task_data, "id": "B", "dependencies": ["A"]}
        task_c = {**valid_task_data, "id": "C", "dependencies": ["A"]}
        task_d = {**valid_task_data, "id": "D", "dependencies": ["B", "C"]}

        queue = QueueModel(tasks=[task_a, task_b, task_c, task_d])
        assert len(queue.tasks) == 4

    def test_complex_cycle_detected(self, valid_task_data):
        """Complex cycle in larger graph is detected."""
        from pydantic import ValidationError

        # A->B, B->C, C->D, D->B (cycle B->C->D->B)
        task_a = {**valid_task_data, "id": "A", "dependencies": []}
        task_b = {**valid_task_data, "id": "B", "dependencies": ["A", "D"]}  # D->B
        task_c = {**valid_task_data, "id": "C", "dependencies": ["B"]}
        task_d = {**valid_task_data, "id": "D", "dependencies": ["C"]}

        with pytest.raises(ValidationError) as exc_info:
            QueueModel(tasks=[task_a, task_b, task_c, task_d])
        assert "Circular dependency" in str(exc_info.value)


# =============================================================================
# models.py: QueueModel Serialization Tests
# =============================================================================


class TestQueueModelSerialization:
    """Tests for QueueModel serialization/deserialization."""

    def test_queue_dump_returns_dict(self, valid_task_data):
        """model_dump returns dictionary with tasks list."""
        queue = QueueModel(tasks=[valid_task_data])
        data = queue.model_dump()
        assert isinstance(data, dict)
        assert "tasks" in data
        assert isinstance(data["tasks"], list)

    def test_queue_dump_json(self, valid_task_data):
        """model_dump_json returns JSON string."""
        queue = QueueModel(tasks=[valid_task_data])
        json_str = queue.model_dump_json()
        assert isinstance(json_str, str)
        assert "task-001" in json_str

    def test_queue_roundtrip_dict(self, valid_task_data):
        """Queue survives dict roundtrip."""
        original = QueueModel(tasks=[valid_task_data])
        data = original.model_dump()
        restored = QueueModel(**data)
        assert restored == original

    def test_queue_roundtrip_json(self, valid_task_data):
        """Queue survives JSON roundtrip."""
        original = QueueModel(tasks=[valid_task_data])
        json_str = original.model_dump_json()
        restored = QueueModel.model_validate_json(json_str)
        assert restored == original

    def test_empty_queue_roundtrip(self):
        """Empty queue survives roundtrip."""
        original = QueueModel(tasks=[])
        data = original.model_dump()
        restored = QueueModel(**data)
        assert restored.tasks == []


# =============================================================================
# Integration: Config + Models Together
# =============================================================================


class TestIntegration:
    """Integration tests combining config and models."""

    def test_task_with_proxy_ports_in_description(self, valid_task_data, clean_env):
        """Tasks can reference proxy configuration values."""
        flash_config = get_proxy_config("flash")
        valid_task_data["description"] = f"Deploy to port {flash_config.port}"

        task = TaskModel(**valid_task_data)
        assert "2412" in task.description

    def test_queue_with_all_status_types(self, valid_task_data):
        """Queue can contain tasks with all status types."""
        tasks = []
        for i, status in enumerate(TaskStatus):
            tasks.append({
                **valid_task_data,
                "id": f"task-{i:03d}",
                "status": status,
            })

        queue = QueueModel(tasks=tasks)
        assert len(queue.tasks) == len(TaskStatus)

        statuses = {t.status for t in queue.tasks}
        assert statuses == set(TaskStatus)
