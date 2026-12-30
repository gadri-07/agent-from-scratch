"""Run once: set up Google Maps and OpenWeather, which every dinner shares."""

from dotenv import load_dotenv

load_dotenv()

from places import APP_TOOLS, get_session


def uses_instant(slug):
    # Instant runs Google Maps without a sign-in. Asking is free, but trying it out would be a paid call
    return slug == "google_maps" and input("Is Instant on in the Composio project's settings? (y/n) ").lower().startswith("y")


session = get_session()
# COMPOSIO: check which apps are already connected
for app in session.toolkits(toolkits=list(APP_TOOLS)).items:
    if app.connection and app.connection.is_active:
        print(f"{app.name} is connected.")
    elif uses_instant(app.slug):
        print(f"{app.name} will run through Instant.")
    else:
        # COMPOSIO: get a link to connect this app
        request = session.authorize(app.slug)
        print(f"\nOpen this link to connect {app.name}:\n{request.redirect_url}\n")
        request.wait_for_connection(timeout=300)
        print(f"{app.name} is connected.")
