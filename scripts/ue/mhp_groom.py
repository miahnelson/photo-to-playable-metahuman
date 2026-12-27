"""Apply playable BP socket placement in transient simulations before BeginPlay."""


def attach(actor, body, placement, log):
    import unreal
    groom = next((c for c in actor.get_components_by_class(unreal.GroomComponent)
                  if c.get_name().startswith("Hair")), None)
    if not groom:
        raise RuntimeError("Missing Hair component for custom groom")
    # Simulate-in-editor can capture the actor before its BeginPlay event has
    # attached Hair. The component otherwise sits at Body's origin by the feet.
    if groom.get_attach_parent() != body or str(groom.get_attach_socket_name()) != "head":
        rule = unreal.AttachmentRule.KEEP_RELATIVE
        if not groom.attach_to_component(body, "head", rule, rule, rule, False):
            raise RuntimeError("Cannot attach the custom groom to Body:head")
    roll, pitch, yaw = placement["rot"]
    groom.set_relative_location_and_rotation(unreal.Vector(*placement["loc"]),
                                             unreal.Rotator(roll=roll, pitch=pitch, yaw=yaw), False, True)
    scale = unreal.Vector(*([placement["scale"]]*3))
    if groom.get_editor_property("relative_scale3d") != scale:
        groom.set_relative_scale3d(scale)
    if groom.get_attach_parent() != body or str(groom.get_attach_socket_name()) != "head":
        raise RuntimeError("Groom attachment did not persist")
    log(f"Hair attached to Body:head, groom {groom.get_world_location()}, head {body.get_socket_location('head')}")
