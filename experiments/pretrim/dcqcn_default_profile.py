"""Selected 2026-11-10 DCQCN defaults; historical profiles remain explicit."""
PARAMETERS = {
 '--dcqcn-model':'dcqcn', '--ecn-scope':'all', '--dcqcn-pacing':'qp',
 '--dcqcn-feedback':'cnp', '--dcqcn-g':str(1/256),
 '--dcqcn-alpha-initial':'1', '--dcqcn-alpha-us':'1',
 '--dcqcn-cnp-us':'1', '--dcqcn-decrease-us':'4',
 '--dcqcn-recovery-us':'30', '--dcqcn-ai-gbps':'0.02',
 '--dcqcn-hai-gbps':'0.05', '--dcqcn-fast-cycles':'1',
 '--dcqcn-min-dec-percent':'90', '--dcqcn-first-cnp-initialize':'off',
 '--dcqcn-clamp-target':'off', '--dcqcn-initial-rate-gbps':'20',
}
def flags():
 return [item for pair in PARAMETERS.items() for item in pair]
