import json

class DependencyValidationError(Exception):
    pass

def load_queue(file_path):
    with open(file_path, 'r') as f:
        data = json.load(f)
    
    for task in data.get("tasks", []):
        task.setdefault("dependencies", [])
        deps = task["dependencies"]
        
        if not isinstance(deps, list):
            raise DependencyValidationError("DEP-001: Dependencies must be a list")
            
        if task.get("id") in deps:
            raise DependencyValidationError("DEP-001: A task cannot depend on itself")
            
    return data