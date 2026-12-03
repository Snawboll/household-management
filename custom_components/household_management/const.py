"""Constants for Household Management."""

DOMAIN = "household_management"

CONF_NAME = "name"

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 1

# Dispatcher signal: a job was added (platforms add its entities).
SIGNAL_JOB_ADDED = f"{DOMAIN}_job_added_{{}}"
