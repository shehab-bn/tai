"""Explicit local workspace inspection for the desktop companion prototype."""
from pathlib import Path

import typer
from fastapi import HTTPException

from tosai.servers.companion_guard import Workspace

app = typer.Typer(help="Inspect a personally selected local workspace.", no_args_is_help=True)


@app.command()
def read(root: Path, path: str):
    """Read one guarded text file from a folder you selected."""
    try:
        result = Workspace(root).read_text(path)
    except (OSError, ValueError, HTTPException):
        typer.echo("Cannot read the selected workspace file.", err=True)
        raise typer.Exit(1) from None
    typer.echo(result)
