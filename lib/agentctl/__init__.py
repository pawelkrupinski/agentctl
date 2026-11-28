


"""agentctl's code: real modules (2026-11-22, the owner: "make the parts real modules").

Each module imports the standard library and the modules before it in MODULES, explicitly, and nothing else: a name
is the module's own or imported. The entry (~/bin/agentctl) imports cli, the composition root: it wires what a module
must not import (`CurrentStore(process_store)`, the condition registry, ...) and holds main. cli's imports reach every module.

MODULES is every module in import order, each after every module it imports (devtools/placemodules.py writes it): the
manifest the quality tools (quality/typecheck.py) and the tests' view of the package (tests/agentctl_view.py) read.
"""
MODULES = ("caches", "procrunner", "conditionregistry", "escalationtable", "psparse", "govpool", "statefile",
           "selfcode", "statemachines", "storecalls", "clock", "filelock", "ids", "timefmt", "livepage", "holdgraph",
           "configfile", "knobread", "watchknobs", "tickknobs", "storeknobs", "storeauth", "redknobs", "blameknobs",
           "queueknobs", "govknobs", "fixerknobs", "leasetable", "offers", "cpu", "core", "texthash", "percentile",
           "tokenerrors", "landedtwin", "ghtally", "workflows", "claudefiles", "allowedpaths", "procs", "machine",
           "notifier", "launchd", "sdnotify", "policy", "backfillexact", "eventtrace", "statsrecords",
           "statsepisodes", "timeline", "checkrows", "networksignatures", "netretry", "classify", "causes",
           "eventrows", "backfill", "workflowcron", "fixchange", "entryfiles", "agewords", "runqueue", "gitrepo",
           "trailers", "repos", "buildview", "clones", "generated", "paths", "ghapp", "config", "fixerrecords",
           "actors", "live", "jvmreap", "beats", "livestream", "forge", "gating", "filelog", "waitingdir",
           "inboxentry", "escalations", "joblog", "hookoutput", "deletions", "inbox", "redrepos", "cistate",
           "gatesummary", "sessionpaths", "runverdict", "owned", "govtickets", "maint", "govbudget", "pressure",
           "govusage", "govfits", "stats", "checkrunjobs", "store", "eventreader", "timelinecmd", "ciruns",
           "context", "notifyurl", "redretired", "ciwhy", "redfixread", "outsideflows", "queuefailure", "landhold",
           "logrotate", "onmain", "worktrees", "worktreelife", "fixerblockers", "landwatch", "runowners",
           "redauthors", "cleanup", "queueuntil", "cleanuppass", "workflowdispatch", "serverhousekeeping",
           "storetoken", "fixersession", "fixerenv", "testtmp", "lander", "conditions", "serverclone",
           "recordingpins", "queuehold", "procwatch", "queuestall", "processorlink", "batchitem", "blameopen",
           "selfci", "runexplain", "runsigs", "redrecord", "leases", "owners", "statusagents", "hostsleep",
           "redfixcheck", "redask", "alertroute", "ownerleases", "land", "generatedregen", "red", "tickservice",
           "stuckruns", "reverts", "issues", "alertclear", "alerts", "explorer", "conflicts", "sessionroll",
           "queueslots", "queue", "queuerecheck", "redfixes", "redland", "identitychange", "eventprojection",
           "changekind", "waiting", "queuesubmit", "gov", "checkslot", "govroute", "govcmd", "upkeep", "checkrun",
           "branches", "batchrun", "redseen", "reduntracked", "redblock", "cliops", "localrecheck", "redopen",
           "redearly", "redverify", "redwaits", "redcrash", "crashloop", "vendordrift", "inboxwait", "landedchange",
           "superseded", "park", "changerows", "changelap", "entrychecks", "queuediff", "queueinfra", "clihandler",
           "cliselftest", "statusrender", "statusqueue", "syncsteps", "outboxflush", "regenholds", "syncworktrees",
           "synclanding", "redgate", "landsteps", "changefields", "redprobechecks", "redprobe", "processorloop",
           "serverreportsteps", "serverhousesteps", "landcancel", "queuerepo", "landstash", "landrefusals",
           "landjoin", "landbaselinecache", "landbaselinerun", "landbaseline", "landcleared", "fixerdispatchblock",
           "orphanreap", "laptoproleholder", "laptoprole", "remotestore", "tunnel", "storestate", "statusline",
           "processstore", "fixerland", "culpritfix", "fixerprompt", "redclaim", "blamerecords", "redvault", "blame",
           "reddispatch", "ask", "redview", "cireport", "watchtick", "recovery", "netwatch", "tools", "redpending",
           "changesubmit", "ciwhycmd", "inboxcli", "orphans", "orphanpass", "maintain", "queuecheck", "checkround",
           "cliprobesstore", "clihandlersmachine", "clihandlerstools", "clihandlersrecords", "cliprocess",
           "cliwiring", "statusheader", "statusreds", "statusstore", "syncplumbing", "syncwatches",
           "syncmaintenance", "redleasecmds", "landrefusal", "landsync", "landsubmit", "tickstate", "landholdcmd",
           "landstatusline", "landfollow", "landsynced", "landnotlanded", "landverdict", "landpushstep", "landinfra",
           "landnetwork", "landchecksrun", "landdryrun", "landdryprecheck", "landchecks", "landloop",
           "escalationsession", "fixerlife", "owner", "ownerwrapper", "offerdispatch", "redlease", "redstep",
           "redhold", "storemetrics", "storeapi", "storecmd", "invariants", "watchdog", "cliprobes", "cliregistry",
           "statusfamilies", "statussections", "statusmachine", "status", "statuspage", "redcli", "syncdispatch",
           "redtickstage", "redtickobserve", "redtickprelude", "redtickopen", "redtickstep", "redtick",
           "redtickothers", "redtickrun", "gatepublish", "redstatus", "syncloop", "reddispatchcmd", "redcommands",
           "servergatesteps", "landstatusentry", "backlogbatchable", "overlapcheck", "batchselect", "batch",
           "queuepush", "batchpush", "batchcheck", "batchtick", "serverchangesteps", "serverbatchsteps", "landawait",
           "serversteps", "processorsetup", "landstatus", "landqueue", "landprecheck", "queueenter", "landuntil",
           "tickloop", "tickcmd", "clihandlersloop", "landqueued", "landworktree", "slots", "clihandlerslanding",
           "clihandlers", "cliparserland", "cliparser", "cli")
