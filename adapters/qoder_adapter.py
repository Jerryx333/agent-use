#!/usr/bin/env python3
"""Adapt the official Qoder CLI's noninteractive mode."""

from cli_runtime import allow_paid, fail, main, request_inputs, workspace_options
from headless_cli import run


def generate(request):
    _, access = workspace_options(request.get("workdir"), request.get("access", "none"))
    if access != "none":
        return fail("invalid_access", True)
    task, model, timeout, options = request_inputs(request, set())
    return run("qodercli", task, timeout, model, paid=allow_paid(options))


if __name__ == "__main__":
    main(generate)
