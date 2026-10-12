from typing import List, Dict, Any
from journal_engine.rules.engine import RuleResult
import json

class ReportGenerator:
    def __init__(self):
        pass

    def generate_json_report(self, results: List[RuleResult], queries: List[str], file_path: str):
        report = {
            "summary": {
                "total_rules_checked": len(results),
                "passed": sum(1 for r in results if r.status == "Pass"),
                "failed": sum(1 for r in results if r.status == "Fail"),
                "auto_fixed": sum(1 for r in results if r.status == "Auto-fixed"),
                "author_queries": len(queries)
            },
            "details": [r.model_dump() for r in results],
            "queries": queries
        }
        
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=4)
            
        return report

    def generate_html_report(self, json_report: Dict[str, Any], file_path: str):
        # A simple HTML template
        html = f"""
        <html>
        <head><title>Compliance Report</title></head>
        <body>
            <h1>Compliance Report</h1>
            <h2>Summary</h2>
            <ul>
                <li>Total Rules Checked: {json_report['summary']['total_rules_checked']}</li>
                <li>Passed: {json_report['summary']['passed']}</li>
                <li>Failed: {json_report['summary']['failed']}</li>
                <li>Auto-fixed: {json_report['summary']['auto_fixed']}</li>
                <li>Author Queries: {json_report['summary']['author_queries']}</li>
            </ul>
            <h2>Details</h2>
            <!-- Details table would go here -->
        </body>
        </html>
        """
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(html)
