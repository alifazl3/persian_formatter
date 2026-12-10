import express, { Application } from "express";
import path from "path";
import { config } from "./config";
import { ShareHandler } from "./handlers/shareHandler";
import { ReportHandler } from "./handlers/reportHandler";
import { createApiRouter } from "./routes";
import { errorHandler } from "./middleware/errorHandler";
import { AuthRouter } from "./auth";
import { Router } from "express";

/** Builds the Express application: JSON API under /api + the static frontend. */
export function createApp(
  shareHandler: ShareHandler,
  reportHandler: ReportHandler,
  authRouter: AuthRouter,
  libraryRouter: Router,
  adminRouter: Router
): Application {
  const app = express();
  app.use(express.json({ limit: "1mb" }));

  // The running release, shown in the page corner (not cached: it changes on deploy).
  app.get("/api/version", (_req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.json({ version: config.version });
  });
  app.use("/api", createApiRouter(shareHandler, reportHandler));
  app.use("/api", authRouter);
  app.use("/api", libraryRouter);
  app.use("/api/admin", adminRouter);

  // Static frontend. The share view (/s/:id) serves the same SPA with the
  // text's link-preview tags; the client reads the id from the path and
  // fetches the content from the API.
  const indexFile = path.join(config.publicDir, "index.html");
  app.use(express.static(config.publicDir, { index: false }));
  app.get("/s/:id", shareHandler.page);
  app.get(["/", "/f/:token", "/date"], (_req, res) => {
    res.sendFile(indexFile);
  });

  app.use(errorHandler);
  return app;
}
