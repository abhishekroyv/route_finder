# Waypoint – route comparison website (Flask + MySQL)

## Setup
1. Install MySQL, then create the tables:
   `mysql -u root -p < schema.sql`
2. Install dependencies (a virtualenv is recommended):
   `pip install -r requirements.txt`
3. Set configuration and run:
   ```
   export SECRET_KEY="a-long-random-string"
   export DB_HOST=localhost DB_USER=root DB_PASSWORD=yourpassword DB_NAME=route_finder
   python app.py
   ```
   (Windows PowerShell: `$env:DB_PASSWORD="yourpassword"`)
4. Open http://127.0.0.1:5000, create an account, log in.

## How it works
- Passwords are hashed (Werkzeug); users and search history live in MySQL.
- Place names are converted to coordinates with OpenStreetMap Nominatim.
- Routes (with alternatives) come from the OpenStreetMap routing servers for car, bicycle or walking.
- Routes are sorted by distance and tagged Shortest / Fastest; click one to highlight it on the map.

## Notes
- The server needs internet access for geocoding, routing and map tiles.
- These are free public services, so keep usage light. For production, use your own Nominatim/OSRM or a paid API.
- For production, also set a strong SECRET_KEY, run behind HTTPS with gunicorn, and don't use debug mode.
"# route_finder" 
# route_finder
# route_finder
