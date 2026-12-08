from uuid import UUID
from backend.main import app
from backend import schemas
from fastapi.routing import APIRoute

def example(schema):
    if "$ref" in schema:
        return example(app.openapi()["components"]["schemas"][schema["$ref"].split("/")[-1]])
    if "anyOf" in schema:
        return example(next(s for s in schema["anyOf"] if s.get("type") != "null"))
    if "enum" in schema: return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object": return {key: example(value) for key,value in schema.get("properties",{}).items() if key in schema.get("required",[])}
    if kind == "array": return []
    if kind == "boolean": return False
    if kind in ("number", "integer"): return 1
    if schema.get("format") == "uuid": return str(UUID(int=1))
    if schema.get("format") == "date-time": return "2026-11-12T12:00:00Z"
    if schema.get("format") == "date": return "2026-11-12"
    return "example-password"

def test_protected_operations_require_authentication(client):
    spec = app.openapi()
    count = 0
    for path, operations in spec["paths"].items():
        if path.endswith(("health", "auth/register", "auth/login", "spotify/callback")): continue
        for method, operation in operations.items():
            url = path
            params = {}
            for parameter in operation.get("parameters", []):
                value = example(parameter["schema"])
                if parameter["in"] == "path": url = url.replace("{"+parameter["name"]+"}", value)
                else: params[parameter["name"]] = value
            kwargs = {"params": params}
            content = operation.get("requestBody", {}).get("content", {})
            if "application/json" in content:
                kwargs["json"] = example(content["application/json"]["schema"])
            elif content:
                kwargs.update(content=b"sample image body", headers={"Content-Type": next(iter(content))})
            response = client.request(method, url, **kwargs)
            assert response.status_code == 401, (method, url, response.text)
            count += 1
    assert count == 61
