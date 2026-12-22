#!/usr/bin/env python3
"""Run Lesson 12: offline replay of a logged heating run. Needs only numpy and matplotlib; Node.js is optional."""
from __future__ import annotations

import sys

import replay

if __name__ == "__main__":
    sys.argv = [sys.argv[0]]
    sys.exit(replay.main())
