"""Numerical guards, independent of the chosen manufacturing process."""

# Length tolerance for round-off, seven orders below the 10 nm plot grid.
# Use the same guard for index searches and decisions. Never round raw readings.
EPS_MM = 1e-12


def positive_area(region):
    """Disregard round-off slivers without a fixed area floor on tiny corners."""
    if region.area > EPS_MM * region.length:
        return True
    # A long tangent elsewhere must not dilute a small real overlap.
    if region.geom_type in ("MultiPolygon", "GeometryCollection"):
        return any(positive_area(part) for part in region.geoms)
    return False


# Centre matching and aperture comparison, not a manufacturing allowance.
REGISTRATION_MM = 0.001
