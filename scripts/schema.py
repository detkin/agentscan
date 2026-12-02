"""A minimal JSON Schema validator and the loader for schemas/{name}.json.

Supported keywords: type, required, properties, additionalProperties, enum, items, pattern,
minimum, maximum, minLength, maxLength. Anything else in a schema is ignored.
"""

import os
import re

import jsonio

SCHEMA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "schemas")

_cache = {}


def names():
    """Every record kind that has a schema, sorted."""
    return sorted(f[:-5] for f in os.listdir(SCHEMA_DIR) if f.endswith(".json"))


def load(name):
    """Return the schema in schemas/{name}.json. Raises ValueError for an unknown name."""
    if name not in _cache:
        if not re.match(r"^[a-z][a-z0-9_-]*$", name or ""):
            raise ValueError("bad schema name: %r" % (name,))
        try:
            _cache[name] = jsonio.read_json(os.path.join(SCHEMA_DIR, name + ".json"))
        except FileNotFoundError:
            raise ValueError("no schema named %r" % (name,))
    return _cache[name]


def _is_type(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def _type_name(value):
    for name in ("null", "boolean", "integer", "number", "string", "array", "object"):
        if _is_type(value, name):
            return name
    return type(value).__name__


def _validate(obj, schema, path, errors):
    where = path or "$"
    wanted = schema.get("type")
    if wanted is not None:
        options = wanted if isinstance(wanted, list) else [wanted]
        if not any(_is_type(obj, option) for option in options):
            errors.append("%s: expected %s, got %s" % (where, " or ".join(options), _type_name(obj)))
            return
    if "enum" in schema and obj not in schema["enum"]:
        errors.append("%s: value is not one of %s" % (where, ", ".join(repr(v) for v in schema["enum"])))
    if isinstance(obj, str):
        if "minLength" in schema and len(obj) < schema["minLength"]:
            errors.append("%s: shorter than %d characters" % (where, schema["minLength"]))
        if "maxLength" in schema and len(obj) > schema["maxLength"]:
            errors.append("%s: longer than %d characters" % (where, schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            errors.append("%s: does not match pattern %s" % (where, schema["pattern"]))
    if _is_type(obj, "number"):
        if "minimum" in schema and obj < schema["minimum"]:
            errors.append("%s: less than %s" % (where, schema["minimum"]))
        if "maximum" in schema and obj > schema["maximum"]:
            errors.append("%s: greater than %s" % (where, schema["maximum"]))
    if isinstance(obj, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(obj):
            _validate(item, schema["items"], "%s[%d]" % (where, index), errors)
    if isinstance(obj, dict):
        props = schema.get("properties") or {}
        for key in schema.get("required") or []:
            if key not in obj:
                errors.append("%s: missing required property %r" % (where, key))
        extra = schema.get("additionalProperties", True)
        for key in sorted(obj):
            child = "%s.%s" % (where, key)
            if key in props:
                _validate(obj[key], props[key], child, errors)
            elif extra is False:
                errors.append("%s: unexpected property %r" % (where, key))
            elif isinstance(extra, dict):
                _validate(obj[key], extra, child, errors)


def validate(obj, schema):
    """Return a list of error strings; an empty list means the object is valid."""
    errors = []
    _validate(obj, schema, "", errors)
    return errors


def check(obj, name):
    """Validate against schemas/{name}.json and raise ValueError listing every problem."""
    errors = validate(obj, load(name))
    if errors:
        raise ValueError("invalid %s record: %s" % (name, "; ".join(errors)))
    return obj
