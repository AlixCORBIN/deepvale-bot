#!/bin/bash
# Raccourci hôte : tools/act.sh "hold w 500" ... [--snap nom]
exec docker exec -u 1000 deepvale-game python3 -W ignore /app/tools/act.py "$@"
