from __future__ import annotations

import sys
from threading import Lock
from typing import Any

from mcp.server import MCPServer

try:
    from .client import CKN_INSTRUCTIONS, CKN_ONLY_POLICY, CellKgClient, connect_arango
except ImportError:
    if __package__:
        raise
    from client import CKN_INSTRUCTIONS, CKN_ONLY_POLICY, CellKgClient, connect_arango
    
DIPPER_GUIDANCE = """
Use this workflow only for a requested dipper search. General questions can
go directly to run_aql; no overview or database-wide schema scan is required.

The arm follows GS-CS-CSD-UBERON, with the CSD dataset node required.
CL is an abstract cell-type concept; CS is a dataset-specific cell set.
Keep them distinct. A CS-CL annotation does not create a direct GS-CL edge.
Dataset-to-tissue evidence is dataset-level context, not a direct CS-tissue edge.

The same gene must also connect to a disease (MONDO) and produce a protein
(PR) targeted by a chemical (CHEMBL). The closing connection is from that
chemical to the SAME disease. Gene, disease, protein, and chemical identity
must remain consistent across all parts of the query.

Draft AQL for the user's requested nodes, arm, collections, and path scope.
Use existing CKN knowledge; inspect only unfamiliar collections/edge records
needed for this question via run_aql. Do not guess edge collection names from
role pairs or physical edge direction from collection names.
Under the user's current CKN convention, the relevant role pairs each have
one relation type. If more predicates are present, filter using actual CKN
attribute names/values. No fixed predicate fields or labels are assumed here.

Additional nodes can be accommodated in agent-drafted, bounded paths.
Return the intervening node IDs and actual edge records; do not silently
equate an indirect path with a direct relationship. Any path-length bound,
predicate restriction, or collection restriction must be reported as scope.

Execute the drafted query with run_aql and bind variables, or supply query
and bind_vars to this tool, which uses the same run_aql execution path.
Express node filters, collection choices, limits, and pagination in AQL and
bind_vars. This tool does not translate the former node_ids/role_collections/
relation_rules/max_hops/limit/offset arguments or build a query automatically.

Return enough node/edge IDs and closure evidence to assess the topology.
A missing qualifying chemical-disease edge must be tested against all
relevant accessible edge collections in the declared scope. Do not infer
absence from a sample, truncated results, a timeout, or a permission error.
Use a complete server-side existence/absence test for each chemical-disease
pair before classifying it; do not sample edges before that test.

Separate dipper classification from gene-disease relation counting.

First identify candidates satisfying the rest of the required topology,
retaining the gene, disease, protein, chemical, and arm/path identities.

For each eligible disease-chemical pair, determine whether a qualifying
direct treatment edge exists within the declared search scope:
- Edge present: full dipper.
- Edge absent: bottomless dipper.

Apply this determination to each corresponding candidate topology.
Do not classify an entire gene-disease relation as exclusively full or
bottomless. The same gene-disease relation, arm, and protein can participate
in a full dipper with one chemical and a bottomless dipper with another.
Finding one full dipper must not exclude other chemicals from consideration.

Only when summarizing gene-disease relations, treat paths sharing the same
gene _id and disease _id as duplicate support for ONE relation. Perform
this aggregation after chemical-specific classification, preserving the
chemicals and supporting paths associated with each classification.

Deduplicate gene-disease summary counts across pages/calls without
discarding distinct dipper matches. Path counts are not independent
evidence or unique gene-disease relation counts. No automatic grouping
or dipper-specific result fields are added by this execution wrapper.
Apply the requested full/bottomless classification filter before the final
result LIMIT or pagination. An earlier candidate cap can exclude qualifying
matches; if one is necessary, disclose it as an incomplete search rather
than claiming that no further matching dippers exist. Inspect the query result and 
its truncation status before reporting findings. The server executes supplied AQL; 
it does not prove that arbitrary supplied AQL implements the requested topology. 
Do not present guidance-only calls, connectivity tests, or unrelated queries as 
completed dipper searches.

The dipper definition specifies required relationships and consistent
entity identities, not a mandatory starting collection, traversal order,
or join order.

Construct AQL around the user's constraints. Searches may begin with a
gene, disease, cell set, cell-type concept, dataset, tissue, protein, or
chemical. Do not force every request through a query that starts from a gene.

For a CL-constrained search, establish the applicable CS nodes through
actual CKN connections. Do not infer that mapping from names alone.
CL constrains the CS-based motif; it does not replace CS or CSD.

Regardless of the starting point, preserve the required topology and
classify each eligible disease-chemical pair before gene-disease summary
aggregation and final result pagination.
""".strip()

DIPPER_DEFINITIONS = {
    "full": (
        "Full big dipper / complete big dipper / complete dipper / full dipper. "
        "Require a direct chemical-disease treatment edge closing the motif."
    ),
    "bottomless": (
        "Bottomless big dipper / incomplete big dipper / broken big dipper / "
        "bottomless dipper / incomplete dipper / broken dipper. "
        "Require all other motif connections and absence of a qualifying direct "
        "chemical-disease treatment edge. This is a CKN repurposing hypothesis, "
        "not an established treatment claim."
    ),
}


def dipper_description(kind: str) -> str:
    return (
        CKN_ONLY_POLICY + "\n\n" + DIPPER_DEFINITIONS[kind]
        + "\n\nWith no query, return guidance for drafting AQL and calling run_aql; "
        "no query is executed. With query and optional bind_vars, execute through "
        "run_aql. Query execution does not certify a topology match.\n\n"
        + DIPPER_GUIDANCE
    )


def create_server(database) -> MCPServer:
    client = CellKgClient(database)
    lock = Lock()
    mcp = MCPServer("cell-kn-aql", instructions=CKN_INSTRUCTIONS)

    @mcp.tool(description=CKN_ONLY_POLICY + "\n\nReturn the cached collection catalog. "
              "Use for introductory questions, not before every specific query.")
    def get_ckn_overview() -> dict[str, Any]:
        with lock:
            return client.overview()

    @mcp.tool(description=CKN_ONLY_POLICY + "\n\nExplicitly refresh collection names/types "
              "for this server session. Does not scan documents or attributes.")
    def refresh_ckn_catalog() -> dict[str, Any]:
        with lock:
            return client.refresh_catalog()

    @mcp.tool(description=CKN_ONLY_POLICY + "\n\nExecute targeted AQL against the CKN. "
              "No prior discovery is required. Use bind variables. The client validates "
              "the native AST and read-only plan before execution, and permits only "
              "reviewed built-in functions. Existing limits remain: a 20-second "
              "execution timeout, 64 MiB query-memory limit, and at most 100 returned "
              "rows. Inspect truncated and paginate or aggregate as needed. "
              "truncated=False means the query cursor was exhausted; "
              "an explicit AQL LIMIT or other restriction still defines search scope.")
    def run_aql(query: str, bind_vars: dict[str, Any] | None = None) -> dict[str, Any]:
        with lock:
            return client.run_aql(query, bind_vars)


    def dipper_request(
        kind: str,
        query: str | None,
        bind_vars: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if query is None:
            if bind_vars is not None:
                raise ValueError("bind_vars requires a query.")
            return {
                "status": "guidance_only",
                "requested_topology": kind,
                "query_executed": False,
                "next_tool": "run_aql",
                "definition": DIPPER_DEFINITIONS[kind],
                "instructions": DIPPER_GUIDANCE,
            }

        # run_aql owns the lock. Acquiring it again here would deadlock.
        result = run_aql(query, bind_vars)
        return {
            **result,
            "requested_topology": kind,
            "query_executed": True,
            "topology_validation": "not_performed_by_server",
        }

    @mcp.tool(description=dipper_description("full"))
    def find_full_dippers(
        query: str | None = None,
        bind_vars: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return dipper_request("full", query, bind_vars)

    @mcp.tool(description=dipper_description("bottomless"))
    def find_bottomless_dippers(
        query: str | None = None,
        bind_vars: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return dipper_request("bottomless", query, bind_vars)

    @mcp.tool(
        description=CKN_ONLY_POLICY
        + "\n\nInspect an AQL execution plan without running the query. "
        "Use on request or when investigating expensive queries, timeouts, "
        "index usage, or full collection scans; it is not required before "
        "every query. Returns optimizer estimates, not actual matches or "
        "measured query runtime. A plan does not validate the query's "
        "biological interpretation or dipper topology. "
        "The same read-only and function validation used for execution applies here. "
        "Call run_aql separately when query execution is wanted."
    )
    def explain_aql(
        query: str,
        bind_vars: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with lock:
            return client.explain_aql(query, bind_vars)

    return mcp

def main() -> None:
    driver, database = connect_arango()
    try:
        mcp = create_server(database)
        print(f"Connected to {database.name}. MCP: http://127.0.0.1:8000/mcp",
              file=sys.stderr, flush=True)
        mcp.run(transport="streamable-http", host="127.0.0.1", port=8000)
    finally:
        driver.close()


if __name__ == "__main__":
    main()
