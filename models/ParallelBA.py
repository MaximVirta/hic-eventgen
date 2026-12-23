#!/bin/python3

#--environment
#VIRTUAL_ENV=/scratch/project_2003154/hydro/hic-eventgen/
#PATH=$VIRTUAL_ENV/bin:$PATH
#XDG_DATA_HOME=$VIRTUAL_ENV/share

import sys
import json

from multiprocessing import Pool
import os
from shutil import move,rmtree

from time import sleep
from glob import glob
from tempfile import mkdtemp,mkstemp
from subprocess import Popen,PIPE,STDOUT,TimeoutExpired
from uuid import uuid4
import signal

def task(taskId, config):
	print("Initialising task...")
	#XXX make sure runEvents.py symbolic link is in its place!
	sys.path.append(config.get("modelBinDir","/scratch/project_2003154/hydro/hic-eventgen/build/bin"));
	import runEvents

	taskIdStr = "{:06x}".format(taskId);
	print("{}: start".format(taskIdStr));

	designDir = config.get("designDir","design");

	useForward = config.get("forward", False);
	useMultWeight = config.get("useMultWeight", False);

	designPoint = glob("{}/*.txt".format(designDir));
	designPoint.sort();
	design = taskId%len(designPoint);
	designAbsPath = os.path.abspath(designPoint[design]);
	label = os.path.basename(designPoint[design]);
	label = os.path.splitext(label)[0];
	uid = uuid4().hex;
	workDir = "/dev/shm/hic-{}-{}".format(taskIdStr,uid);
	os.makedirs(workDir,exist_ok=True);
	#this should be better, but gives an OSError on work nodes:
	#workDir = mkdtemp(prefix="hic-",dir="/dev/shm/");
	print("{}: wd: {}".format(taskIdStr,workDir));
	oldwd = os.getcwd();
	os.chdir(workDir);

	centDet = config.get("centDet",False);

	resultsFileName = "results-{}".format(label);
	argv = ["--particles={}.hdf".format(resultsFileName),"--nevents","{}".format(config.get("eventsPerProc",100)),
		"--logfile={}.log".format(resultsFileName),"--tmpdir={}".format(workDir),
		"--lattice-size={}".format(config.get("lattice-size", 0.1)),
		"@{}".format(designAbsPath),resultsFileName+".dat"];
	if centDet:
		argv = argv + ["--centDet"]
		argv = argv[1:]; #omit --particles argument
	else:
		argv = argv + [f"--bmax={config.get('bmax', 13.0)}"]
	def parseArgsProxy():
		nonlocal argv;
		return runEvents.parser.parse_args(args=argv),None;
	runEvents.parse_args_checkpoint = parseArgsProxy;
	runEvents.main();
	#XXX does it sys.exit here^^ on TERM/INT??

	print("{}: hydro done; running analysis.".format(taskIdStr));

	os.chdir(oldwd);

	binning = config.get("binning","PbPb5020");

	outputDir = "{}/{}".format(config.get("outputDir","/scratch/project_2003154/defaultBA"),label);
	os.makedirs(outputDir,exist_ok=True);

	print("output directory: {}".format(outputDir));

	#---------------------------------
	if not centDet:
		print("{}: Invoke analysis with {}".format(taskIdStr,binning));
		finalName = "{}/AnalysisResults.root".format(workDir);
		p1 = Popen([config.get("anaBin","/projappl/project_2003112/hydro/jetscape-analysis-new/main"),"-s",binning,
			"--pTmin","{}".format(config.get("pTmin",0.2)),"--pTmax","{}".format(config.get("pTmax",5.0)), "--deltaEta","{}".format(config.get("deltaEta",0.0)),
			"--absEtaMin","{}".format(config.get("absEtaMin",0.4)), "--absEtaMax","{}".format(config.get("absEtaMax",0.8)), "--absEtaMaxVnPt","{}".format(config.get("absEtaMaxVnPt",0.8)),"--addObs","\"{}\"".format(config.get("addObs","sc ac spc")),
			"--forwardCent", "1" if useForward else "0",
			"--binning", "{}".format(config.get("binningMode", "PbPb_cent")),
			"--forwardCentBinning", "{}".format(config.get("forwardBinning", "")),
			"--useMultWeight", "1" if useMultWeight else "0",
			"--param",str(int(label)),"-o",finalName,"{}/{}.hdf".format(workDir,resultsFileName)]); #PbPb LHC
		p1.wait();
		finalResults = "{}/AnalysisResults-{}-{}-{}.root".format(outputDir,label,taskIdStr,uid);
	else:
		finalName = "{}/{}.dat".format(workDir,resultsFileName); #for centrality determination, the final file is the .dat file
		finalResults = "{}/results-{}-{}-{}.dat".format(outputDir,label,taskIdStr,uid);

	print("moving {} -> {}".format(finalName,finalResults));

	#move afterwards to avoid corrupt files in output dir
	move(finalName,finalResults);
	os.chmod(finalResults,0o666);

	print("{}: removing workDir.".format(taskIdStr));
	rmtree(workDir);

	print("{}: all done.".format(taskIdStr));


if __name__ == '__main__':
	try:
		config = sys.argv[1];
		print("Using config {}.".format(config));
	except:
		config = "ParallelBA.json";
		print("Using default config {}.".format(config));
	
	try:
		with open(config,"r") as jf:
			js = json.load(jf);
	except:
		print("Unable to load config file {}".format(config));
		sys.exit(1);

	cpuCount = js.get("cpuCount",128);

	#https://stackoverflow.com/questions/11312525/catch-ctrlc-sigint-and-exit-multiprocesses-gracefully-in-python
	exitSignal = False;
	def signalHandler(sig, frame):
		global exitSignal;
		print("exit signal caught.");
		exitSignal = True;
	#disable signal handler so that the worker processes
	#can inherit it.
	osig1 = signal.signal(signal.SIGINT,signal.SIG_IGN);
	osig2 = signal.signal(signal.SIGTERM,signal.SIG_IGN);
	with Pool(processes=cpuCount) as p:
		#FIXME: using signalHandler blocks signal in workers
		#restore a signal handler for the main process
		#signal.signal(signal.SIGINT,osig1);
		#signal.signal(signal.SIGTERM,osig2);
		signal.signal(signal.SIGINT,signalHandler);
		signal.signal(signal.SIGTERM,signalHandler);
		taskId = js.get("taskId", 0); #<--- TODO, make this random
		while not exitSignal:
			if len(p._cache) >= cpuCount:
				sleep(5);
				continue;

			print("submit {:06x}".format(taskId));
			p.apply_async(task,args=(taskId,js));

			taskId += 1;

		print("terminating...");
		p.terminate(); #sends SIGTERM
		p.join(10);
		print("join() complete.");
	print("done.");

