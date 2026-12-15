# Floo Handler

[Floo](https://getfloo.com) runs production web apps built by agents, with
managed Postgres, auth, scheduled jobs and storage managed through its API
and MCP server. This handler connects ezdata to the managed Postgres
database of a Floo app, so its tables can be read, written, extracted and
exposed like any other ezdata source. It extends the shared `SqlConnector`
with the `postgresql+psycopg2` dialect, the same way `supabase_handler`
does.

## Connection arguments

Copy the values from the `DATABASE_URL` in your Floo app's environment,
either as one string or split into fields:

* `url`: the full connection URI (for example the app's `DATABASE_URL`).
  When set, it overrides the fields below.
* `host`: the Floo managed Postgres host name
* `port`: the port to use when connecting (usually `5432`)
* `user`: the user to authenticate
* `password`: the password to authenticate the user
* `database`: database name
* `sslmode`: optional libpq sslmode, for example `require`

## Usage

Add a data source of type `floo` with the arguments above; `_discover()`
registers this handler automatically, no other wiring is needed.
