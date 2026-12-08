# Public demo build

> This copy uses synthetic resolver groups, people, Slack channels, services and links. It does not contain the real resolver ownership dataset.

# ISM Resolver Groups

A Flask-based internal dashboard for resolver ownership and escalation information.

## Included

- Responsive CSS Grid layout
- Dark glassmorphism UI with a three-colour Coolbet-style accent outline
- Search by resolver, person, Slack channel, service, responsibility, etc.
- Filter by V1/V2 and team
- Add, edit and delete resolver groups
- SQLite by default for zero-config local development
- MySQL-ready through `DATABASE_URL`
- Seed data on first launch

## 1. Create a virtual environment

```bash
python3 -m venv .venv
```

`-m` tells Python to run a module, and `venv` is Python's built-in virtual-environment module. `.venv` is the folder that will contain the isolated environment.

Activate it:

```bash
source .venv/bin/activate
```

## 2. Install dependencies

```bash
python -m pip install -r requirements.txt
```

- `-m pip` runs pip through the currently selected Python interpreter.
- `install` installs packages.
- `-r` means read package names from the supplied requirements file.

## 3. Create your local environment file

```bash
cp .env.example .env
```

`cp` copies a file. Here it copies the example configuration into the local `.env` file.

## 4. Run the project

```bash
python app.py
```

Open:

`http://127.0.0.1:5000`

The SQLite database is created automatically on first launch.

## MySQL later

Create a MySQL database/user and set this in `.env`:

```text
DATABASE_URL=mysql+pymysql://ism_user:password@127.0.0.1:3306/ism_resolver_groups
```

The application code does not need to change.

## Health endpoint

`GET /health` returns:

```json
{"status":"ok"}
```

## Run the automated tests

After installing the dependencies:

```bash
python -m unittest discover -s tests -v
```

- `-m` tells Python to run a module.
- `unittest` is Python's built-in test framework.
- `discover` searches for test files automatically.
- `-s tests` sets the starting directory to `tests` (`-s` means **start directory**).
- `-v` means **verbose**, so each test name and result is displayed.

## Render deployment

This project can also be hosted on Render if we just want to put it online and share the dashboard.

The repository already has `render.yaml`, so after putting the project on GitHub it can be connected to Render as a Web Service.

Render uses:

```text
Build command: pip install -r requirements.txt
Start command: gunicorn app:app
```

`gunicorn` is used instead of `python app.py` because Flask's built in server is mainly for local development.

The included `.python-version` keeps Render on Python 3.14.10.

### Important about the database

The current `instance/resolver_groups.db` is included so the online demo starts with the same resolver data as this project copy.

On Render Free the filesystem is temporary. So adding/editing/deleting something from the hosted dashboard can work while the service is running, but those changes may disappear after a restart, redeploy or when the free service spins down.

For showing the project this is fine. If the team later wants to use it as a real shared tool, move the database to Postgres/MySQL or use persistent storage.
