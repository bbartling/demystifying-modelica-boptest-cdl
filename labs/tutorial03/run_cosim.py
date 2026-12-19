"""Lesson 3 entry point. Library: cosim_lib.py; EnergyPlus API loop: cosim_engine.py."""
from cosim_lib import *  # noqa: F403 — tests import this module by name
from cosim_engine import main, run_cosim

if __name__ == "__main__":
    main()