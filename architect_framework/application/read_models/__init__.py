"""Application read models: one implementation of the run read port (decision D-23).

The package exists so that the boundary rule ``read-models-inward`` has a real package to govern (task M10-02).
Task M11-01 puts the implementation of ``architect_framework.domain.ports.read_port.RunReadPort`` here. It may
depend on the domain and on the application kernel; it may never import interfaces, the Console or infrastructure.
"""
