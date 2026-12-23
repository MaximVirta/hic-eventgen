import glob
import numpy as np
from tqdm import tqdm
import sys

param = sys.argv[3];
systemFolder = sys.argv[2]
system = sys.argv[1]

systemFolders = {"AuAu200": "BA3_MAP_A", "PbPb2760": "PbPb_2760", "PbPb5020": "PbPb5020_BA3_MAP_A"}
#systemFolders = {"AuAu200": "AuAu_200_validation", "PbPb2760": "PbPb_2760_CentDet_validation", "PbPb5020": "PbPb5020_validation"}

ofile = open("{}_cents/fullOutput_{}.txt".format(system, param),"w");
outfile = open("{}_cents/max_cents_{}.csv".format(system, param),"w");
outfile_forward = open("{}_cents/max_cents_forward_{}.csv".format(system, param),"w");

species = [
    ('pion', 211),
    ('kaon', 321),
    ('proton', 2212),
    ('Lambda', 3122),
    ('Sigma0', 3212),
    ('Xi', 3312),
    ('Omega', 3334),
]

# fully specify numeric data types, including endianness and size, to
# ensure consistency across all machines
float_t = '<f8'
int_t = '<i8'
complex_t = '<c16'

# results "array" (one element)
# to be overwritten for each event
form = [
    ('initial_entropy', float_t),
    ('nsamples', int_t),
    ('dNch_deta', float_t),
    ('dNch_deta_forward', float_t),
    ('dET_deta', float_t),
    ('dN_dy', [(s, float_t) for (s, _) in species]),
    ('mean_pT', [(s, float_t) for (s, _) in species]),
    ('pT_fluct', [('N', int_t), ('sum_pT', float_t), ('sum_pTsq', float_t)]),
    ('flow', [('N', int_t), ('Qn', complex_t, 8)]),
    ('b', float_t)
    #('bmax', float_t)
];
#results = np.fromfile("out.dat", dtype=[

resultsList = [];
fileFolder = "{}/{}/*.dat".format(systemFolder, param);
print("Starting with: {}".format(fileFolder));
ofile.write("Folder: 0\n\n")
for s in tqdm(glob.glob(fileFolder)):
	results = np.fromfile(s,dtype=form);
	for dNdeta,dNdeta_forward,b in zip(results["dNch_deta"],results["dNch_deta_forward"],results["b"]):
		resultsList.append((dNdeta,dNdeta_forward,b));

	#print(len(resultsList));
resultsList_forward = sorted(resultsList,key=lambda t: -t[1]);
resultsList = sorted(resultsList,key=lambda t: -t[0]);
resultsCount = len(resultsList);

#print(resultsList)
# 1% bins through 10%, then the coarser bins above that
cent = np.array([0,1,2,3,4,5,6,7,8,9,10,15,20,25,30,35,40,45,50,60,70,80,90,100]);
cent1 = [(cent[k],cent[k+1]) for k in range(0,cent.size-1)];
fullArray = np.zeros((len(cent1), 5));
l=0;
print(f"Number of events: {resultsCount}")
for a,b in cent1:
	r = resultsList[int(a/100*resultsCount):int(b/100*resultsCount)];
	r_forward = resultsList_forward[int(a/100*resultsCount):int(b/100*resultsCount)];
	m = np.array([t[0] for t in r]).mean();

	fullArray[l,0] = r[-1][0];
	fullArray[l,1] = r[0][0];
	fullArray[l,2] = m;
	fullArray[l,3] = r[0][1];
	fullArray[l,4] = r[-1][1];

	l+=1;
	ofile.write("{:.0f} - {:.0f} %: dN/deta = {} (max {}) (mean = {}), b0 = {}, b1 = {} \n".format(a,b,r[-1][0],r[0][0],m,r[0][1],r[-1][1]));
	#print("{:.0f} - {:.0f} %: dN/deta = {}".format(a,b,len(resultsList)));
	#print(f"{r[0][0]:4.0f} - {r[0][1]:4.0f} - {r_forward[0][0]:4.0f} - {r_forward[0][1]:4.0f}");
	outfile.write("{},".format(r[0][0]));
	outfile_forward.write(f"{r_forward[0][1]},");
	#ofile.write("\n")
l=0;
'''
for a,b in cent1:
	dN = np.mean(fullArray[l,0]);
	dN_std = np.std(fullArray[l,0]);
	if (dN!=0):
		dN_ratio = dN_std/dN;
	else:
		dN_ratio = 0;
	max = np.mean(fullArray[l,1]);
	max_std = np.std(fullArray[l,1]);
	max_ratio = max_std/max;
	mean = np.mean(fullArray[:,l,2]);
	mean_std = np.std(fullArray[:,l,2]);
	mean_ratio = mean_std/mean;
	b0 = np.mean(fullArray[:,l,3]);
	b1 = np.mean(fullArray[:,l,4]);
	# csv file format: dN/deta, N_max, mean, b0, b1
	ofile.write("{:.0f} - {:.0f} %: dN/deta = {} (std ratio: {}), max {} (std ratio: {}), mean = {} (std ratio: {}) \n".format(a,b,dN,dN_ratio,max,max_ratio,mean,mean_ratio));
	outfile.write("{},{},{},{},{}\n".format(dN,max,mean,b0,b1));
	l+=1;
'''
ofile.close();
outfile.close();
outfile_forward.close();
