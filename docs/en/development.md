# Development

## Write your own connection type

Create the file `app/plugins/mytype.py` – it is loaded automatically:

```python
from .base import ConnectionPlugin, Field

class MyType(ConnectionPlugin):
    type_id = "mytype"
    label = "My device"
    description = "Reads values from my device."
    connection_fields = [Field("host", "IP-Adresse", required=True)]
    variable_fields = [Field("address", "Adresse", required=True)]

    def connect(self):
        ...  # open the connection, raise an exception on error

    def disconnect(self):
        ...

    def read(self, variables):
        # variables: [{"id": 1, "name": "...", "address": "..."}]
        return {v["id"]: 42.0 for v in variables}
```

* `read()` returns a value or an exception per variable. If a variable is missing from the result, nothing is written in this cycle.
* Optionally `supports_browse = True` and `browse()` for "Search variables": a list of `{"name", "label", "info", "params", "scale"?, "group"?, "meter"?}`.
* Forms are generated automatically from `connection_fields`/`variable_fields`.
* Labels are written in German (they are the translation keys); translate new texts in `app/static/lang/*.json` (`tools/i18n_check.py`).
* Optionally `validate_variable(params)`: checks variable parameters when saving (exception with message = rejected), e.g. the formula syntax.
* Optionally `endpoint()` or the class attributes `transport` (`"tcp"`/`"udp"`) and `default_port`, so that *Test connection* knows where the connection goes. Default: fields `host`/`port`/`url`.
* On Windows add the new `type_id` to the self-test (`app/win_main.py`).

## Maintaining the wiki

The wiki lives in `docs/de` and `docs/en` (same file names in both languages). The settings tables between `<!-- AUTO:… -->` markers are generated:

```sh
python tools/gen_docs.py           # regenerate tables from the program (--check only checks)
pip install mkdocs-material mkdocs-static-i18n
mkdocs serve                       # preview at http://127.0.0.1:8000
```

On every push to `main` GitHub Actions builds the website (GitHub Pages).

## Release

Bump `VERSION` in `app/main.py` and add the section to `CHANGELOG.md`. The push to `main` builds the Docker image and Windows EXE and creates the release `v<version>`. Its description comes from `.github/release-notes/v<version>.md` (hand-written notes DE/EN), otherwise from the CHANGELOG section (`tools/release_notes.py`).
