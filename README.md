# TRICC
 
## Overall approach:

### Steps

The transformation is in three steps:

The first depends on the authoring tools; currently we are using Draw.io but hopefully we could use a more userfriendly front end in the future, "only" this steps would need replacements

the 2 next steps depends of the target L4, it is in 2 steps because the transformaiton steps will be likely shared by many L4, it strutcure how the algortihme is implemtented (unloop, task achivemnent checked ... ) then come the export step that will translate the content so an L4 can read it 

some L4 will support only 1 tranformation strategy when other multipless


#### input strategy


##### sequence

1. read input file(s) to generate all activities
2. inject the activity in the place holder
3. load the order
4. load the scheduled/calcualted triggers

##### detailed steps

###### Generate the activities

this 
- reads the input files,
- create the nodes
- parse CQL
- create the graph from the edges betweens nodes
- load media
- list the starts (so far only one is supported )

###### Inject activities 

- replace the link node by the activity definition themself but not with their inner content

##### load order

- by defaul the cpq-common-process is use but the authoring tool might define other (Warning, in that case the L4 might not be compatible if it expect named segments)

##### load calculated triggers

TODO code and docs

[] Define the structure on Tricc

[] Define the structure on drawio

[] Define how this will me manageed by the transform/export strategies

#### tranform strategy

##### sequence

1. generate implementations
2. extend activity

##### details

######  Generate implementations

Transform the definition from the input strategy into an implementaiton activities (e.g applying display type): it could be one or several actities, for example one per segment or simply several stage of a consultation 

all implementation should have at least one start, all activity inside implementation MUST be instance not definition


######  Extend activities

From the implementaiton start, start by unlooping, then inject the activity graph in the implementation graph, and rebase the flow coming out of the activity to come out the activity end instead


#### export strategy 

##### sequence

1. addapt the implementation graph to the target technology 


## Edges

    the edge are in general labeless unless for :
    - after a select multiple: can setup quick rhombus for the number of choice selected, an opperator is required (<>=)
    - after a yes/no quesiton or rhombus:  'Yes', 'No', 'Continue' (translation can be added in the code ). These become edge `condition`s (`ISTRUE` / rhombus expression vs `not(…)`).
    - before a calculate to put weight: integer only

XLSForm (og, like oo): **one** `.xlsx` per project; pages are groups; calculate rows at the end of the survey sheet then `version()`; names `[0-9A-Za-z_]` via `get_export_name`. Isolated calculates (no edge from start) are walked, not left as a dangling post-pass. See `migration/07-xlsform-export.md` and `migration/11-runtime-and-odk-parity.md`.

## Nodes

there is 2 famillies of nodes:
  - SQUENCE: used to define sequence / logic
  - TASK / ACTIVITY: used to define an actions
    - Message
    - Calculation
    - data capture

### Sequence
  - starts
  - rhombus
  - ends

### task

task have more properties:
- concept: host the information of the what(message, data collected ... )
  - archetype
  - datatype
- displaytype


## Shape

    tricc_type:

### Rhombus

    tricc_type:

### calculate

    tricc_type: calculate

### Negate/Exclusive

    tricc_type:not

### Select Multiple

    tricc_type:select_multiple

#### options

    tricc_type:select_option

### Select one

    tricc_type:select_one


#### Select YesNo

Not yet supported
#### options

    tricc_type:select_option
### Text

    tricc_type:text

### Note

    tricc_type:note

### Decimal

    tricc_type:decimal

### Enrichment

node that target another node to enrich it

#### Image

#### Hint

    tricc_type:hint-message

#### Help

Commcare only, not yet supported

    tricc_type:help-message

#### Not available

Diplay a checkbox to indicate that the data cannot be capture

    tricc_type:not_available


### Links

Node that are made to link page of jump witnin a page

#### Start

#### Activity Start

#### activity end

#### End

#### Page/Container


## attributes

### tricc_type

    rhombus: fetch data
    goto: start the linked activity within the target activity
    start: main start of the algo
    activity_start: start of an activity (link in)
    link_in
    link_out
    count: count the number of valid input
    add: add counts
    (DEPRECATED)container_hint_media:
    activity:
    #select_yesno:
    select_option:
    hint:
    help:
    exclusive:
    end:
    activity_end:
    edge:
    page:
    note:
    calculate:
    select_multiple:
    select_one:
    decimal:
    integer:
    text:

### expression
replace the calcualte deducted by inputs
### expression_inputs
adds a calcualte to the one deducted by inputs

### default
not supported yet

### save
will create a calculate with the same name
- obs: observation: save the option as a calcualte obs_[name of the option]
  - can be written obs.[othername].[snomedCode]
- diag: diagnostic/classification save the option as a calcualte diag_[name of the option]
- flag: calculate save the option as a calcualte is_[name of the option]



### name
Mandatory

### label
Not a real property to add, it is simply the text display in the boxes


# notes

## advanced interpretation of the edges:

Activity instances: if there is more that 1 instance of a single actity then the 1+ activity will be displayed only if the previous one were not, to do that the GoTO node are replaced by a path and a rombhus, the path got to the activitvy and rhombus and the next node (if any) are attached to the rhombus that is use to wait that the activity

the node folowing an 1+ activity will be display after the activy OR instead of the activity

Select multiple: if followed by a calculate (rhombus included) the calculate will be equal to the number of selected option BUT opt_none
if not a calculate then relevance will be used unless it is "required" then condition will be at least 1 selection

the Rhombus act as an AND between its imputs and its reference BUT it is an OR beween the inputs
(input1 OR input2 OR input3) AND reference

## start nodes

### Main start

    the flow required at least 1 main start node, but in case of cdss output strategy , several could be used given that they have a 'process' atrribute

    here is the list of the CPG process, this will be the execution oder too:

        - 'registration',
        - 'triage',
        - 'emergency-care',
        - 'local-urgent-care',
        - 'actue-tertiary-care',
        - 'history-and-physical',
        - 'diagnostic-testing',
        - 'determine-diagnosis',
        - 'provide-counseling',
        - 'dispense-medications',
        - 'monitor-and-follow-up-of-patient',
        - 'alerts-reminders-education',
        - 'discharge-referral-of-patient',
        - 'charge-for-service',
        - 'record-and-report' 


# READ Xressource

https://jgraph.github.io/drawio-tools/tools/convert.html

option can have only incoming edge from images to be placed as option$

# Note

## generation of the expressions [get_node_expressions]

### add calcualte:

 - Non or No will generate a negate node
 - save adds a calcualte
 - a rhombus will generate a calcualte in reference unless is is already the case (no left expression too)

### if the node is a calculate [get_node_expression, calculate = true]

    then we calculate based on the previous nodes: [get_prev_node_expression]
        - if a "fake" calculate (Rhombus, exclusion) then get the underlying expression (should not depend of Calcualte = true) [get_calculation_terms]
        - if a Select, manage it as a calculate too (should not depend of Calcualte = true) [get_calculation_terms]
        - else get the expression via  [get_calculation_terms] [get_prev_node_expression , calculate = False] -> get_node_expression for the prev node

### if the node is NOT a calculate [get_node_expression, calculate = false]

