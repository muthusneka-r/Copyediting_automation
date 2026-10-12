import os
import csv
from datetime import datetime

class AuditLogger:
    def __init__(self, log_dir: str = "audit_logs"):
        env_dir = os.environ.get("AUDIT_LOG_DIR") or os.environ.get("AUDIT_LOGS_DIR")
        if env_dir:
            self.log_dir = env_dir
        elif os.path.exists(os.path.join(os.getcwd(), "backend", log_dir)):
            self.log_dir = os.path.join(os.getcwd(), "backend", log_dir)
        else:
            self.log_dir = os.path.join(os.getcwd(), log_dir)
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_file = os.path.join(self.log_dir, f"audit_{datetime.now().strftime('%Y%m%d')}.csv")
        self._init_file()

    def _init_file(self):
        if not os.path.exists(self.log_file):
            with open(self.log_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Timestamp",
                    "Rule_ID",
                    "Action",
                    "Original_Text",
                    "Suggested_Text",
                    "Applied_Text"
                ])

    def log_action(self, rule_id: str, action: str, original: str, suggested: str, applied: str = ""):
        with open(self.log_file, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                datetime.now().isoformat(),
                rule_id,
                action,
                original,
                suggested,
                applied
            ])
