import os
import json
from typing import Dict, Any


class ProfileDB:
    @staticmethod
    def load_profile(profile_name: str) -> Dict[str, Any]:
        """Loads a publisher profile JSON configuration."""
        configs_dir = os.path.join(os.getcwd(), "configs", "profiles")
        profile_path = os.path.join(configs_dir, profile_name)
        
        if not os.path.exists(profile_path):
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
                return merged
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
        configs_dir = os.path.join(os.getcwd(), "configs", "profiles")
        os.makedirs(configs_dir, exist_ok=True)
        profile_path = os.path.join(configs_dir, profile_name)
        try:
            with open(profile_path, "w", encoding="utf-8") as f:
                json.dump(profile_data, f, indent=2)
            return True
        except Exception:
            return False
