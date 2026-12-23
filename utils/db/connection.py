"""The database connection of a test run.

Test runs are separate pytest processes, so they cannot use the connection the Database tab opened. Instead the tab,
once connected, puts its settings in environment variables (publish_connection); every run started from the GUI
inherits them, and the run opens its own connection on its first DB step (db_client). In CI the pipeline sets the same
variables from its secret variables. The password is only ever in the environment: never on a command line, in a log
or in the report.
"""
import atexit
import os
import threading

from utils.env_vars import EnvVar

_SETTINGS = (EnvVar.IRIS_DB_HOST, EnvVar.IRIS_DB_PORT, EnvVar.IRIS_DB_NAMESPACE, EnvVar.IRIS_DB_USER,
             EnvVar.IRIS_DB_PASSWORD, EnvVar.IRIS_JDBC_JAR)
_REQUIRED = (EnvVar.IRIS_DB_HOST, EnvVar.IRIS_DB_NAMESPACE, EnvVar.IRIS_DB_USER, EnvVar.IRIS_DB_PASSWORD)


class DbNotConnected(Exception):
    pass


def publish_connection(host, port, namespace, username, password, jar_path=None):
    """Give the runs started from now on this connection (the Database tab calls it once connected)."""
    os.environ[EnvVar.IRIS_DB_HOST] = str(host)
    os.environ[EnvVar.IRIS_DB_PORT] = str(port or 1972)
    os.environ[EnvVar.IRIS_DB_NAMESPACE] = str(namespace)
    os.environ[EnvVar.IRIS_DB_USER] = str(username)
    os.environ[EnvVar.IRIS_DB_PASSWORD] = str(password)
    if jar_path:
        os.environ[EnvVar.IRIS_JDBC_JAR] = str(jar_path)
    else:
        os.environ.pop(EnvVar.IRIS_JDBC_JAR, None)


def clear_connection():
    """Runs started from now on get no connection (the Database tab calls it on disconnect)."""
    for name in _SETTINGS:
        os.environ.pop(name, None)


def _setting(name):
    value = (os.environ.get(name) or "").strip()
    # An Azure Pipelines variable that is not defined reaches the step as its own text, e.g. '$(IRIS_DB_HOST)'.
    return "" if value.startswith("$(") else value


def connection_settings():
    """The connection settings of this process, or None when it was given none."""
    if not all(_setting(name) for name in _REQUIRED):
        return None
    return {"host": _setting(EnvVar.IRIS_DB_HOST), "port": _setting(EnvVar.IRIS_DB_PORT) or "1972",
            "namespace": _setting(EnvVar.IRIS_DB_NAMESPACE), "username": _setting(EnvVar.IRIS_DB_USER),
            "password": os.environ.get(EnvVar.IRIS_DB_PASSWORD), "jar_path": _setting(EnvVar.IRIS_JDBC_JAR) or None}


def describe_connection():
    """'user@host:port/namespace' for the report, without the password."""
    settings = connection_settings()
    if not settings:
        return "no connection"
    return f"{settings['username']}@{settings['host']}:{settings['port']}/{settings['namespace']}"


_client = None
_lock = threading.Lock()


def db_client():
    """The run's connection, opened on first use and shared by every test case of the process."""
    global _client
    with _lock:
        if _client is not None and _client.is_connected():
            return _client
        settings = connection_settings()
        if settings is None:
            raise DbNotConnected(
                "This test case runs a DB query, but the run has no database connection. Connect on the Database "
                "tab, then start the run again. In CI, set " + ", ".join(n.value for n in _REQUIRED) +
                " (and " + EnvVar.IRIS_DB_PORT.value + ", " + EnvVar.IRIS_JDBC_JAR.value + " if needed).")
        from utils.iris_db import IrisDBClient          # imports jaydebeapi only when a DB step runs
        client = IrisDBClient(**settings)
        client.connect()
        _client = client
        return _client


def set_db_client(client):
    """Use this client instead of opening one (tests)."""
    global _client
    with _lock:
        _client = client


@atexit.register
def close_db_client():
    global _client
    with _lock:
        if _client is not None:
            try:
                _client.disconnect()
            except Exception:
                pass
            _client = None
