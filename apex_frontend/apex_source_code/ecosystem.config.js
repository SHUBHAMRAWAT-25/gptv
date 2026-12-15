module.exports = {
    apps: [
      {
        name: "APEX_FRONTEND 234242",
        script: "./node_modules/next/dist/bin/next", 
        args: "start -H 172.17.180.60 --port 5002",
        exec_mode: "cluster",
        instances: 1,
        cwd: "/app/home/apex_source_code/",
        autorestart: true,
        watch: false,
        max_memory_restart: "1G",
        restart_delay: 1000,
        max_restart: 4,
         env: {
           NODE_ENV: "production",
           // JWT_SECRET is read from the .env file
         },
        log_date_format: "YYYY-MM-DD HH:mm:ss",
      },
    ],
  };

