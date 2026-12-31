"""Thin client of SGTransit's versioned, offline read-only Python contract."""
from sg_transit.api import API_VERSION, TransitTools, reject_constant, tools_main

if API_VERSION != 1:
    raise RuntimeError('Unsupported SGTransit backend API; install the documented compatible backend.')

if __name__ == '__main__':
    tools_main()
