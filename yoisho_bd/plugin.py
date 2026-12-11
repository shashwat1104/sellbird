"""Registers Yoisho BD OS with Sellbird (entry point ``sellbird.extensions``)."""

from __future__ import annotations

from yoisho_bd import (api, commands, engine, followups, livecheck, mslogin, outreach, peoplefinder, replies, risky,
                       server, signature)


def install(registry) -> None:
    signature.install()
    registry.add_router(api.router)
    registry.add_send_rule("yoisho.relationship", outreach.send_rule_for(api.store))
    registry.add_send_rule("yoisho.risky", risky.send_rule_for(api.store))
    registry.add_tick_step("yoisho.followups", followups.tick_step)
    registry.add_tick_step("yoisho.replies", replies.tick_step)
    registry.add_tick_step("yoisho.peoplefinder", peoplefinder.tick_step)
    registry.add_tick_step("yoisho.risky", risky.tick_step)
    registry.add_cli_command(
        "yoisho-dashboard", server.configure_dashboard,
        help="Yoisho: run Yoisho BD OS (Sellbird's dashboard with Yoisho's screens)")
    registry.add_cli_command(
        "yoisho-check", livecheck.configure,
        help="Yoisho: test web search, website reading and Claude on this server")
    registry.add_cli_command(
        "yoisho-import", commands.configure_import,
        help="Yoisho: import clients, partners or competitors from a CSV file")
    registry.add_cli_command(
        "yoisho-status", commands.configure_status,
        help="Yoisho: count organizations, opportunities and tasks")
    registry.add_cli_command(
        "yoisho-score", commands.configure_score,
        help="Yoisho: rescore every organization from stored evidence")
    registry.add_cli_command(
        "yoisho-engine", engine.configure,
        help="Yoisho: run the work cycle (read replies, send approved email)")
    registry.add_cli_command(
        "yoisho-microsoft-login", mslogin.configure,
        help="Yoisho: connect the Microsoft 365 sending mailbox with a sign-in code")
    registry.add_cli_command(
        "yoisho-online", commands.configure_online,
        help="Yoisho: set up, check or switch off the online address")
