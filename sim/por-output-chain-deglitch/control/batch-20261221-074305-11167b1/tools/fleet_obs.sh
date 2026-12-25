#!/bin/bash
# Append the fleet's own capacity summary once a minute (read-only).
while true; do
  timeout 60 uvx --from "klayout-tools==0.10.0" klt sim --list-jobs 2>&1 | sed -n 2,3p | tr '\n' ' ' >> fleet-observations.txt
  echo >> fleet-observations.txt
  sleep 60
done
