import json
import os
from typing import Dict, Any, List, Optional

class RuleManager:
    def __init__(self, rules_file: str):
        self.rules_file = rules_file
        self.rules = self._load_rules()

    def _load_rules(self) -> Dict[str, Any]:
        if not os.path.exists(self.rules_file):
            return {"mappings": {}}
        try:
            with open(self.rules_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {"mappings": {}}

    def save_rules(self):
        with open(self.rules_file, 'w', encoding='utf-8') as f:
            json.dump(self.rules, f, indent=4, ensure_ascii=False)

    def get_recipe(self, operation_type: str) -> Optional[List[Dict[str, Any]]]:
        """İşlem tipine göre kayıtlı adımları döndürür."""
        mapping = self.rules.get("mappings", {}).get(operation_type)
        if mapping:
            return mapping.get("steps")
        return None

    def learn_new_rule(self, operation_type: str, steps: List[Dict[str, Any]], description: str = ""):
        """Yeni bir işlem tipi ve adımlarını kaydeder."""
        if "mappings" not in self.rules:
            self.rules["mappings"] = {}
        
        self.rules["mappings"][operation_type] = {
            "description": description,
            "steps": steps
        }
        self.save_rules()
        print(f"✅ Yeni kural öğrenildi: {operation_type}")
