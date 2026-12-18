"""Run the project API in an isolated, non-billable local validation profile."""

import argparse
import os
from pathlib import Path

from offline_guard import install

parser = argparse.ArgumentParser()
parser.add_argument("--test-double", action="store_true")
args = parser.parse_args()
root = Path(__file__).resolve().parents[2]
profile = os.environ.get("DEEPTUTOR_LOCAL_PROFILE", "g1")
if profile not in {"g1", "learning"}:
    raise SystemExit("Unknown local runtime profile")
expected = (
    root / ".local" / ("learning-home" if profile == "learning" else "runtime-home")
).resolve()
if Path(os.environ.get("DEEPTUTOR_HOME", "")).resolve() != expected:
    raise SystemExit("Use manage.py: runtime home must be the project G1 directory")
install()
os.environ["LEARNER_STUDIO_OFFLINE_TRIAL"] = "1"
from deeptutor.services.config import ensure_runtime_settings_files, get_runtime_settings_service
from deeptutor.services.config.model_catalog import get_model_catalog_service
from deeptutor.services.settings.interface_settings import get_ui_settings, replace_ui_settings

ensure_runtime_settings_files()
settings = get_runtime_settings_service()
system = settings.load_system()
system.update(
    {
        "version_check_enabled": False,
        "backend_port": 8019,
        "frontend_port": 3019,
        "backend_workers": 1,
        "sandbox_allow_subprocess": False,
        "capability_routing_enabled": False,
        "cors_origins": ["http://127.0.0.1:3019"],
    }
)
settings.save_system(system)
settings.save_auth({"enabled": False})
settings.save_integrations({"pocketbase_url": "", "turn_coordination": {"backend": "memory"}})
parsing = settings.load_document_parsing()
parsing["engine"] = "text_only"
settings.save_document_parsing(parsing)
ui_path = expected / "data/user/settings/interface.json"
ui = (
    get_ui_settings()
    if ui_path.exists()
    else {"language": "zh", "response_language": "zh", "theme": "snow"}
)
ui["enabled_optional_tools"] = []
replace_ui_settings(ui)
catalog_service = get_model_catalog_service()
catalog = catalog_service.load()
for service in catalog["services"].values():
    service.update({"active_profile_id": None, "active_model_id": None, "profiles": []})
catalog["connections"] = []
if args.test_double:
    catalog["services"]["llm"] = {
        "active_profile_id": "g1-double",
        "active_model_id": "g1-double-model",
        "profiles": [
            {
                "id": "g1-double",
                "name": "G1 本地测试替身",
                "binding": "openai",
                "base_url": "http://127.0.0.1:8020/v1",
                "api_key": "local-test-only",
                "api_format": "openai_chat",
                "wire_api": "chat_completions",
                "models": [
                    {
                        "id": "g1-double-model",
                        "name": "本地测试替身（非真实模型）",
                        "model": "g1-local-test-double",
                        "context_window": 32000,
                        "capabilities": {
                            "tools": False,
                            "vision": False,
                            "json_output": False,
                            "reasoning": False,
                        },
                    }
                ],
            }
        ],
    }
catalog_service.save(catalog)
import uvicorn

uvicorn.run("deeptutor.api.main:app", host="127.0.0.1", port=8019, workers=1, loop="asyncio")
