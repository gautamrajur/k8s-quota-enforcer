#!/usr/bin/env python3
import os
import sys

import click
import httpx
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

console = Console()
API_URL = os.environ.get("QUOTA_ENFORCER_API_URL", "http://localhost:8000")


def api_request(method: str, endpoint: str, **kwargs) -> dict:
    url = f"{API_URL}{endpoint}"
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.request(method, url, **kwargs)
            if resp.status_code == 204:
                return {}
            if resp.status_code >= 400:
                raise click.ClickException(f"API Error: {resp.json().get('detail', resp.text)}")
            return resp.json()
    except httpx.ConnectError:
        raise click.ClickException(f"Cannot connect to {API_URL}. Is the server running?")
    except httpx.TimeoutException:
        raise click.ClickException("Request timed out")


@click.group()
@click.version_option(version="1.0.0")
def cli():
    """Manage Kubernetes namespaces with resource quotas."""
    pass


@cli.command()
@click.option("--name", "-n", required=True, help="Namespace name")
@click.option("--team", "-t", required=True, help="Team name")
@click.option("--template", "-T", type=click.Choice(["dev", "staging", "prod"]), default="dev")
def create(name: str, team: str, template: str):
    """Create a namespace with resource quotas."""
    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as p:
        p.add_task(description=f"Creating '{name}'...", total=None)
        result = api_request("POST", "/namespaces", json={"name": name, "team": team, "environment": template})

    console.print(Panel(
        f"[green]Created '{name}'[/green]\n\nTeam: {result['team']}\nEnvironment: {result['environment']}",
        title="Success", border_style="green"
    ))

    if result.get("quota"):
        q = result["quota"]
        console.print(f"\n[bold]Quotas:[/bold] CPU={q['cpu']}, Memory={q['memory']}, Pods={q['pods']}")

    if result.get("limits"):
        lim = result["limits"]
        console.print(f"[bold]Limits:[/bold] Default={lim['container_default_cpu']}/{lim['container_default_memory']}, Max={lim['container_max_cpu']}/{lim['container_max_memory']}")


@cli.command("list")
def list_namespaces():
    """List all managed namespaces."""
    result = api_request("GET", "/namespaces")

    if not result["namespaces"]:
        console.print("[yellow]No namespaces found.[/yellow]")
        return

    table = Table(title="Managed Namespaces")
    table.add_column("Name", style="cyan")
    table.add_column("Team", style="green")
    table.add_column("Environment", style="yellow")
    table.add_column("Status")

    for ns in result["namespaces"]:
        table.add_row(ns["name"], ns["team"], ns["environment"], ns["status"])

    console.print(table)
    console.print(f"[dim]Total: {result['total']}[/dim]")


@cli.command()
@click.argument("name")
def status(name: str):
    """Show namespace details and usage."""
    result = api_request("GET", f"/namespaces/{name}")

    console.print(Panel(
        f"[bold cyan]{result['name']}[/bold cyan]\nTeam: {result['team']}\nEnvironment: {result['environment']}",
        title="Namespace", border_style="blue"
    ))

    if result.get("usage"):
        u = result["usage"]
        table = Table(title="Resource Usage")
        table.add_column("Resource", style="cyan")
        table.add_column("Used", style="yellow")
        table.add_column("Limit", style="green")
        table.add_column("%")

        for res, used, limit, pct in [
            ("CPU", u["cpu_used"], u["cpu_limit"], u["cpu_percent"]),
            ("Memory", u["memory_used"], u["memory_limit"], u["memory_percent"]),
            ("Pods", str(u["pods_used"]), str(u["pods_limit"]), u["pods_percent"]),
        ]:
            color = "red" if pct > 95 else "yellow" if pct > 85 else "green"
            table.add_row(res, used, limit, f"[{color}]{pct}%[/{color}]")

        console.print(table)


@cli.command()
@click.argument("name")
@click.option("--yes", "-y", is_flag=True, help="Skip confirmation")
def delete(name: str, yes: bool):
    """Delete a namespace."""
    if not yes and not click.confirm(f"Delete namespace '{name}'? This removes all resources."):
        console.print("[yellow]Cancelled.[/yellow]")
        return

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), console=console) as p:
        p.add_task(description=f"Deleting '{name}'...", total=None)
        api_request("DELETE", f"/namespaces/{name}")

    console.print(f"[green]Deleted '{name}'[/green]")


@cli.command()
def templates():
    """List quota templates."""
    result = api_request("GET", "/templates")
    table = Table(title="Templates")
    table.add_column("Name", style="cyan")
    table.add_column("Default", style="green")

    for t in result["templates"]:
        table.add_row(t, "Yes" if t == result["default"] else "")

    console.print(table)


@cli.command()
@click.argument("name")
def template(name: str):
    """Show template details."""
    result = api_request("GET", f"/templates/{name}")
    q, lim = result["quota"], result["limits"]

    console.print(Panel(f"[bold cyan]{name}[/bold cyan]", title="Template", border_style="blue"))
    console.print(f"[bold]Quotas:[/bold] CPU={q['cpu']}, Memory={q['memory']}, Pods={q['pods']}")
    console.print(f"[bold]Limits:[/bold] Default={lim['container_default_cpu']}/{lim['container_default_memory']}, Max={lim['container_max_cpu']}/{lim['container_max_memory']}")


@cli.command()
def health():
    """Check API health."""
    try:
        r = api_request("GET", "/health")
        k8s = "Connected" if r["kubernetes_connected"] else "Disconnected"
        color = "green" if r["status"] == "healthy" else "red"
        console.print(Panel(
            f"Status: [{color}]{r['status']}[/{color}]\nKubernetes: {k8s}\nVersion: {r['version']}",
            title="Health", border_style=color
        ))
    except click.ClickException as e:
        console.print(f"[red]Health check failed: {e.message}[/red]")
        sys.exit(1)


if __name__ == "__main__":
    cli()
