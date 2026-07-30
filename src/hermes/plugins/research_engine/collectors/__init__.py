"""Collectors for the Historical Research Engine.

Each collector is responsible for gathering historical data from
a specific source (exchange APIs, RSS feeds, web scraping) and
converting it into ResearchEvent dataclass instances.

This is a NO LLM zone - purely deterministic Python.
"""
