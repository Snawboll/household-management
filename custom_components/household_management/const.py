"""Constants for Household Management."""

DOMAIN = "household_management"

CONF_NAME = "name"

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 4  # 2 from 0.5.0: kinds, estimates; 3 from 0.9.0: stages, materials, lead time, rooms to jobs; 4 from 0.10.0: stage waits, last started, last round

# Dispatcher signal: a job was added (platforms add its entities).
SIGNAL_JOB_ADDED = f"{DOMAIN}_job_added_{{}}"
# Dispatcher signal: a session was started (platforms add its entities).
SIGNAL_SESSION_ADDED = f"{DOMAIN}_session_added_{{}}"
