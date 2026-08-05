import os
import json
from typing import Dict, Any


class ProfileDB:
    @staticmethod
    def load_profile(profile_name: str) -> Dict[str, Any]:
        """Loads a publisher profile JSON configuration."""
        # Check standard config profiles directory
        configs_dir = os.path.join(os.getcwd(), "configs", "profiles")
        profile_path = os.path.join(configs_dir, profile_name)
        
        if not os.path.exists(profile_path):
            # Fallback to direct name match or default sage_india
            profile_path = os.path.join(configs_dir, "sage_india.json")
            
        try:
            with open(profile_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            # Safe fallback profile
            return {
                "publisher": "Default",
                "checkers": ["front_matter", "headings", "consistency", "references"]
            }

    @staticmethod
    def save_profile(profile_name: str, profile_data: Dict[str, Any]) -> bool:
        """Saves or updates a publisher profile configuration."""
        configs_dir = os.path.join(os.getcwd(), "configs", "profiles")
        os.makedirs(configs_dir, exist_ok=True)
        profile_path = os.path.join(configs_dir, profile_name)
        try:
            with open(profile_path, "w", encoding="utf-8") as f:
                json.dump(profile_data, f, indent=2)
            return True
        except Exception:
            return False
