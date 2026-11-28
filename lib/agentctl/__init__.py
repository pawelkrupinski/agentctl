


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
           "actors", "live", "jvmreap", "beats", "livestream", "filelog", "waitingdir", "inboxentry", "escalations",
           "inbox", "sessionpaths", "govtickets", "govbudget", "pressure", "govusage", "govfits", "store",
           "eventreader", "timelinecmd", "landhold", "logrotate", "serverhousekeeping", "storetoken", "fixersession",
           "fixerenv", "testtmp", "queuehold", "procwatch", "clihandler", "queuerepo", "landstash",
           "fixerdispatchblock", "forgeapi", "forge", "gating", "joblog", "hookoutput", "deletions", "redrepos",
           "cistate", "gatesummary", "runverdict", "owned", "maint", "stats", "checkrunjobs", "ciruns", "context",
           "notifyurl", "redretired", "ciwhy", "redfixread", "outsideflows", "queuefailure", "onmain", "worktrees",
           "worktreelife", "fixerblockers", "runowners", "redauthors", "cleanup", "queueuntil", "cleanuppass",
           "workflowdispatch", "lander", "conditions", "serverclone", "recordingpins", "queuestall", "processorlink",
           "batchitem", "blameopen", "selfci", "runexplain", "runsigs", "redrecord", "leases", "owners",
           "statusagents", "hostsleep", "redfixcheck", "redask", "alertroute", "ownerleases", "land",
           "generatedregen", "red", "tickservice", "stuckruns", "reverts", "issues", "alertclear", "alerts",
           "explorer", "conflicts", "sessionroll", "queueslots", "queue", "queuerecheck", "redfixes", "redland",
           "identitychange", "eventprojection", "changekind", "waiting", "queuesubmit", "gov", "checkslot",
           "govroute", "govcmd", "upkeep", "checkrun", "branches", "batchrun", "redseen", "reduntracked", "redblock",
           "cliops", "localrecheck", "redopen", "redearly", "redverify", "redwaits", "redcrash", "crashloop",
           "vendordrift", "inboxwait", "landedchange", "superseded", "park", "changerows", "changelap",
           "entrychecks", "queueinfra", "cliselftest", "statusrender", "statusqueue", "syncsteps", "outboxflush",
           "regenholds", "syncworktrees", "synclanding", "redgate", "landsteps", "changefields", "redprobechecks",
           "redprobe", "processorloop", "serverreportsteps", "serverhousesteps", "landcancel", "landrefusals",
           "landjoin", "landbaselinecache", "landbaselinerun", "landbaseline", "landcleared", "orphanreap",
           "laptoproleholder", "laptoprole", "remotestore", "tunnel", "storestate", "statusline", "processstore",
           "fixerland", "culpritfix", "fixerprompt", "redclaim", "blamerecords", "redvault", "blame", "reddispatch",
           "recovery", "netwatch", "tools", "changesubmit", "orphans", "orphanpass", "maintain", "cliprobesstore",
           "clihandlersmachine", "clihandlerstools", "cliprocess", "cliwiring", "statusheader", "statusstore",
           "syncplumbing", "syncwatches", "syncmaintenance", "redleasecmds", "landrefusal", "landsync", "landsubmit",
           "landholdcmd", "landstatusline", "landsynced", "landinfra", "escalationsession", "fixerlife", "owner",
           "ownerwrapper", "offerdispatch", "statusfamilies", "syncdispatch", "redtickstage", "redtickobserve",
           "redtickprelude", "redtickopen", "reddispatchcmd", "backlogbatchable", "overlapcheck", "batchselect",
           "batch", "askreddecide", "ask", "redview", "cireport", "ciwhycmd", "inboxcli", "clihandlersrecords",
           "statusreds", "tickstate", "landnotlanded", "landverdict", "landpushstep", "landchecksrun", "redlease",
           "redhold", "storemetrics", "storeapi", "storecmd", "invariants", "watchdog", "cliprobes", "cliregistry",
           "statussections", "statusmachine", "status", "statuspage", "redcli", "redstatus", "syncloop",
           "redcommands", "landstatusentry", "landstatus", "landwatchlook", "landwatch", "queuediff", "queuecheck",
           "checkround", "queuepush", "batchpush", "batchcheck", "batchtick", "serverchangesteps", "watchtick",
           "redpending", "landfollow", "landnetwork", "landdryrun", "landdryprecheck", "landchecks", "landloop",
           "redstep", "redtickstep", "redtick", "redtickothers", "redtickrun", "gatepublish", "servergatesteps",
           "serverbatchsteps", "landawait", "serversteps", "processorsetup", "landqueue", "landprecheck",
           "queueenter", "landuntil", "tickloop", "tickcmd", "clihandlersloop", "landqueued", "landworktree",
           "slots", "clihandlerslanding", "clihandlers", "cliparserland", "cliparser", "cli")
