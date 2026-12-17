from wipetrail.geo import maps


def test_layers_decode():
    countries = maps.world_countries()
    states = maps.us_states()
    assert len(countries) > 200
    assert {s.name for s in states} >= {"North Carolina", "California", "Alaska"}
    nc = next(s for s in states if s.name == "North Carolina")
    min_lon, min_lat, max_lon, max_lat = nc.bbox
    assert -85 < min_lon < max_lon < -75
    assert 33 < min_lat < max_lat < 37


def test_view_fits_points_and_aspect():
    pts = [maps.MapPoint("Durham", 35.99, -78.9, 3), maps.MapPoint("Raleigh", 35.78, -78.64, 1)]
    view = maps.fit_view(pts, 16 / 9)
    assert view[0] < -78.9 and view[2] > -78.64
    assert view[1] < 35.78 and view[3] > 35.99


def test_points_project_inside_the_frame():
    pts = [maps.MapPoint("Durham", 35.99, -78.9, 3), maps.MapPoint("Wilson", 35.72, -77.92, 1)]
    scene = maps.build_scene(pts, 600, 400)
    for sp in scene.points:
        assert 0 < sp.x < 600 and 0 < sp.y < 400
    assert scene.points[0].r > scene.points[1].r
    assert {label.text for label in scene.labels} == {"Durham (3)", "Wilson"}
    assert scene.land and scene.borders


def test_svg_escapes_labels():
    svg = maps.render_svg([maps.MapPoint("<script>", 51.5, -0.12, 1)])
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_empty_map_shows_default_view():
    assert maps.render_svg([]).startswith("<svg")
