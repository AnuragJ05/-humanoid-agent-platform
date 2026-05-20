"""Channel adapters live here.

Importing the package itself does NOT import the adapters — that lets each
adapter pull its own optional SDK lazily, and keeps the registry's bootstrap
order independent of import order. Pull the specific module you need
(`from app.channels.slack import SlackChannel`).
"""
