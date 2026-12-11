"""Constants for Household Management."""

DOMAIN = "household_management"

CONF_NAME = "name"

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 2  # 2 from 0.5.0: job kinds, estimates, durations

# Dispatcher signal: a job was added (platforms add its entities).
SIGNAL_JOB_ADDED = f"{DOMAIN}_job_added_{{}}"
