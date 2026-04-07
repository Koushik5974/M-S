import json


def get_key_columns(mapping_df, level):
    keys = mapping_df[
        (mapping_df["is_key"] == "YES") &
        (mapping_df["level"] == level)
    ]["source_path"].tolist()

    unique_keys = []
    for key in keys:
        if key not in unique_keys:
            unique_keys.append(key)

    return unique_keys


def _candidate_paths(path):
    paths = [path]

    if "." in path:
        paths.append(path.split(".")[-1])

    return paths


def extract_value(row, path):
    if not path:
        return None

    if isinstance(row, dict):
        lower_key_map = {str(key).lower(): key for key in row.keys()}

        for candidate in _candidate_paths(path):
            actual_key = candidate if candidate in row else lower_key_map.get(candidate.lower())

            if actual_key is None:
                continue

            value = row.get(actual_key)
            if value not in [None, "", "NULL"]:
                return value

    keys = path.split(".")
    value = row

    for key in keys:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception:
                return None

        if isinstance(value, dict):
            lookup_key = key if key in value else next(
                (actual for actual in value if str(actual).lower() == key.lower()),
                None,
            )
            value = value.get(lookup_key) if lookup_key is not None else None
        elif isinstance(value, list):
            collected = []
            for item in value:
                if not isinstance(item, dict):
                    continue

                lookup_key = key if key in item else next(
                    (actual for actual in item if str(actual).lower() == key.lower()),
                    None,
                )

                if lookup_key is not None:
                    collected.append(item[lookup_key])

            value = collected if collected else None
        else:
            return None

        if value is None:
            return None

    return value


def build_key(row, key_paths):
    values = []

    for path in key_paths:
        value = extract_value(row, path)

        if value is None:
            value = "NULL"
        elif isinstance(value, float):
            value = int(value)

        values.append(str(value).strip())

    return "|".join(values)
