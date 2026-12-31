const path = require("path");

module.exports = {
  apps: [
    {
      name: "schedule-task",
      script: "run.py",
      interpreter: path.join(__dirname, "venv/bin/python"),
      cwd: __dirname,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      time: true,
      env: {
        PYTHONUNBUFFERED: "1",
      },
    },
  ],
};
