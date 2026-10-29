import os
import json
import re
import copy
from typing import Dict, Any

_PROFILE_CACHE: Dict[str, Dict[str, Any]] = {}


def get_configs_dir() -> str:
    """Robustly resolve the configs directory across new backend and legacy locations."""
    env_dir = os.environ.get("CONFIGS_DIR")
    if env_dir and os.path.exists(env_dir):
        return env_dir
    # Relative to this file: journal_engine/core/rules_db.py -> journal_engine -> core -> backend
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    candidate1 = os.path.join(base_dir, "configs")
    if os.path.exists(candidate1):
        return candidate1
    candidate2 = os.path.join(os.getcwd(), "backend", "configs")
    if os.path.exists(candidate2):
        return candidate2
    candidate3 = os.path.join(os.getcwd(), "configs")
    if os.path.exists(candidate3):
        return candidate3
    return candidate1


class ProfileDB:
    @classmethod
    def clear_cache(cls):
        """Clears in-memory profile cache."""
        _PROFILE_CACHE.clear()

    @staticmethod
    def load_profile(profile_name: str) -> Dict[str, Any]:
        """Loads a publisher profile JSON configuration."""
        cache_key = (profile_name or "").strip().lower()
        if cache_key in _PROFILE_CACHE:
            return copy.deepcopy(_PROFILE_CACHE[cache_key])

        configs_dir = os.path.join(get_configs_dir(), "profiles")
        
        # Support common display names and aliases for supported profiles
        # Note: 'Journal of Education for Sustainable Development' is an independent Sage journal
        # and must NOT resolve to 'jsd.json' (Journal of Surgical Dermatology).
        alias_map = {
            "jsd": "jsd.json",
            "jsd.json": "jsd.json",
            "journal_of_surgical_dermatology": "jsd.json",
            "journal of surgical dermatology": "jsd.json",
            "journal of surgical dermatology (jsd)": "jsd.json",
            "journal of education for sustainable development": "sage_india.json",
            "journal of sustainable development": "sage_india.json",
            "jesd": "sage_india.json",
            "sage_india": "sage_india.json",
            "sage india": "sage_india.json",
            "sage_india.json": "sage_india.json",
            "si": "sage_india.json",
            "unisc": "unisc_risepoint.json",
            "unisc.json": "unisc_risepoint.json",
            "unisc_risepoint": "unisc_risepoint.json",
            "unisc_risepoint.json": "unisc_risepoint.json",
            "unisc risepoint": "unisc_risepoint.json",
            "unisc / risepoint": "unisc_risepoint.json",
            "unisc risepoint core style guide": "unisc_risepoint.json",
            "unisc risepoint core style guide.json": "unisc_risepoint.json",
            "unisc_risepoint_core_style_guide": "unisc_risepoint.json",
            "unisc_risepoint_core_style_guide.json": "unisc_risepoint.json",
        }
        clean_name = (profile_name or "").strip().lower()
        if clean_name in alias_map:
            resolved_filename = alias_map[clean_name]
        else:
            norm = re.sub(r"[\s\-_/]+", " ", clean_name).strip()
            if norm.startswith("unisc") or "risepoint" in norm:
                resolved_filename = "unisc_risepoint.json"
            elif not clean_name.endswith(".json"):
                resolved_filename = f"{clean_name}.json"
            else:
                resolved_filename = profile_name

        profile_path = os.path.join(configs_dir, resolved_filename)
        
        if not os.path.exists(profile_path):
            alt_path = os.path.join(get_configs_dir(), resolved_filename)
            if os.path.exists(alt_path):
                profile_path = alt_path
            else:
                profile_path = os.path.join(configs_dir, "sage_india.json")
            
        try:
            with open(profile_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                
            if "extends" in data:
                base_profile = ProfileDB.load_profile(data["extends"])
                # Merge base with current, current overwrites base
                merged = base_profile.copy()
                # for lists like checkers, we can just overwrite them or append
                for k, v in data.items():
                    if k != "extends":
                        merged[k] = v
                _PROFILE_CACHE[cache_key] = copy.deepcopy(merged)
                return merged
            _PROFILE_CACHE[cache_key] = copy.deepcopy(data)
            return data
            
        except Exception as e:
            print(f"Failed to load profile {profile_name}: {e}")
            return {
                "publisher": "Default",
                "checkers": ["front_matter", "headings", "consistency", "references"]
            }

    @staticmethod
    def save_profile(profile_name: str, profile_data: Dict[str, Any]) -> bool:
        """Saves or updates a publisher profile configuration."""
        _PROFILE_CACHE.clear()
        configs_dir = os.path.join(get_configs_dir(), "profiles")
        os.makedirs(configs_dir, exist_ok=True)
        profile_path = os.path.join(configs_dir, profile_name)
        try:
            with open(profile_path, "w", encoding="utf-8") as f:
                json.dump(profile_data, f, indent=2)
            return True
        except Exception:
            return False
