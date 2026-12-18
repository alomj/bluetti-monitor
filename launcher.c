#include <Python.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (!isatty(STDERR_FILENO)) {
        const char *home = getenv("HOME");
        if (home) {
            char path[1024];
            snprintf(path, sizeof(path), "%s/Library/Logs/Bluetti Monitor.log", home);
            freopen(path, "a", stdout);
            freopen(path, "a", stderr);
        }
    }
    setenv("__PYVENV_LAUNCHER__", PROJECT_DIR "/.venv/bin/python", 1);
    setenv("PYTHONUNBUFFERED", "1", 1);
    char **args = calloc(argc + 2, sizeof(char *));
    args[0] = argv[0];
    args[1] = PROJECT_DIR "/app.py";
    for (int i = 1; i < argc; i++) {
        args[i + 1] = argv[i];
    }
    return Py_BytesMain(argc + 1, args);
}
