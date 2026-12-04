import initTelemetry from "./telemetry/init.js";

// Initialize telemetry first, before anything else.
initTelemetry();

import FontAwesomeIconLoader from "./fontawesome";

FontAwesomeIconLoader();

import defineGcdsComponents from "./gcds.js";

defineGcdsComponents();
