# D:\Jinvexa\Agents\DependencyAgent.py

import asyncio
import json
import re
from typing import Dict, List, Any, Optional, Set
from collections import defaultdict

# Change from relative to absolute imports
from Agents.jinvexa.BaseAgent import BaseAgent
from Agents.jinvexa.models.KnowledgeGraph import KnowledgeGraph, KnowledgeNode


class DependencyAgent(BaseAgent):
    """
    Agent responsible for mapping dependencies between concepts.
    Builds a knowledge graph showing what concepts depend on what.
    """
    
    def __init__(self, llm_client: Any, config: Optional[Dict] = None):
        super().__init__("DependencyAgent", llm_client)
        self.config = config or {}
        
        # Pre-defined dependency mappings for common topics
        self.known_dependencies = self._load_known_dependencies()
    
    async def process(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """Build dependency graph from concepts"""
        concepts = input_data.get("concepts", {})
        main_topic = concepts.get("main_topic", "")
        subtopics = concepts.get("subtopics", [])
        
        # Build the graph
        graph = await self.build_dependency_graph(main_topic, subtopics)
        
        return {
            "main_topic": main_topic,
            "graph": graph,
            "nodes": len(graph.nodes),
            "edges": sum(len(edges) for edges in graph.adjacency.values())
        }
    
    async def build_dependency_graph(
        self,
        main_topic: str,
        subtopics: List[str]
    ) -> KnowledgeGraph:
        """Build a complete dependency graph concurrently across concepts."""
        graph = KnowledgeGraph()
        all_concepts = [c for c in ([main_topic] + subtopics) if c]

        def _ensure_node(concept_name: str) -> str:
            cid = concept_name.lower().replace(" ", "_")
            if cid not in graph.nodes:
                graph.add_node(KnowledgeNode(id=cid, name=concept_name, difficulty="intermediate"))
            return cid

        for concept in all_concepts:
            _ensure_node(concept)

        sem = asyncio.Semaphore(2)
        deps_cache: Dict[str, List[str]] = {}

        async def _cached_deps(name: str) -> List[str]:
            key = name.strip().lower()
            if key in deps_cache:
                return deps_cache[key]
            async with sem:
                res = await self._get_dependencies(name)
            deps_cache[key] = res
            return res

        first_level = await asyncio.gather(*(_cached_deps(c) for c in all_concepts))
        unique_deps: List[str] = []
        seen_deps: Set[str] = {c.strip().lower() for c in all_concepts}
        for concept, deps in zip(all_concepts, first_level):
            concept_id = _ensure_node(concept)
            for dep in deps:
                dep_id = _ensure_node(dep)
                graph.add_edge(concept_id, dep_id)
                key = dep.strip().lower()
                if key not in seen_deps:
                    seen_deps.add(key)
                    unique_deps.append(dep)

        if self.config.get("recursive", True) and unique_deps:
            second_level = await asyncio.gather(*(_cached_deps(d) for d in unique_deps[:6]))
            for dep, deeper_deps in zip(unique_deps[:6], second_level):
                dep_id = _ensure_node(dep)
                for deeper_dep in deeper_deps:
                    deeper_id = _ensure_node(deeper_dep)
                    graph.add_edge(dep_id, deeper_id)

        return graph
    
    async def _get_dependencies(self, concept: str) -> List[str]:
        """Get dependencies for a concept"""
        
        # Check known dependencies first (exact or case-insensitive)
        if concept in self.known_dependencies:
            return self.known_dependencies[concept]
        lower_map = {k.lower(): v for k, v in self.known_dependencies.items()}
        if concept.strip().lower() in lower_map:
            return lower_map[concept.strip().lower()]
        
        # Use LLM if available
        if self.llm:
            return await self._get_dependencies_with_llm(concept)
        
        # Fallback to common patterns
        return self._get_dependencies_heuristic(concept)
    
    async def _get_dependencies_with_llm(self, concept: str) -> List[str]:
        """Get dependencies using LLM"""
        
        prompt = f"""
        What are the prerequisite concepts needed to understand "{concept}"?
        
        Return a list of concepts in JSON array format.
        Example: ["Python", "Statistics", "Linear Algebra"]
        
        Only include direct prerequisites, not everything related.
        """
        
        try:
            response = await self.llm.complete(prompt)
            match = re.search(r"\[.*\]", response, re.DOTALL)
            deps = json.loads(match.group() if match else response)
            if isinstance(deps, list):
                return [str(d) for d in deps]
        except Exception:
            pass
        
        return []
    
    def _get_dependencies_heuristic(self, concept: str) -> List[str]:
        """Get dependencies using heuristics"""
        
        # Common dependency patterns
        patterns = {
            "Machine Learning": ["Python", "Statistics", "Linear Algebra", "Calculus"],
            "Deep Learning": ["Machine Learning", "Python", "Linear Algebra", "Calculus"],
            "Neural Networks": ["Linear Algebra", "Calculus", "Python"],
            "NLP": ["Machine Learning", "Python", "Linguistics"],
            "Computer Vision": ["Machine Learning", "Python", "Image Processing"],
            "Transformers": ["Deep Learning", "Neural Networks", "Attention", "Self-Attention"],
            "LLM": ["Transformers", "Deep Learning", "NLP"],
            "LangGraph": ["Python", "FastAPI", "Agents", "LLMs"],
            "FastAPI": ["Python", "REST", "JSON", "Async Programming"],
            "Docker": ["Linux", "Containers"],
            "Kubernetes": ["Docker", "Linux", "Networking"],
            "React": ["JavaScript", "HTML", "CSS"],
            "Node.js": ["JavaScript"],
            "Python": ["Programming Basics"],
            "Java": ["Programming Basics"],
            "Rust": ["Programming Basics", "Memory Management"],
            "Statistics": ["Mathematics", "Probability"],
            "Linear Algebra": ["Mathematics"],
            "Calculus": ["Mathematics"],
            "Attention": ["Matrix Multiplication", "Vectors", "Softmax"],
            "RAG": ["Vector Databases", "Embeddings", "LLMs", "Retrieval"],
            "Agents": ["LLMs", "Function Calling", "Memory", "Planning"],
        }
        
        return patterns.get(concept, [f"{concept} Basics"])
    
    def _load_known_dependencies(self) -> Dict[str, List[str]]:
        """Load known dependency mappings"""
        return {
            "Machine Learning": ["Python", "Statistics", "Linear Algebra", "Calculus"],
            "Deep Learning": ["Machine Learning", "Python", "Linear Algebra", "Calculus"],
            "Neural Networks": ["Linear Algebra", "Calculus", "Python"],
            "NLP": ["Machine Learning", "Python"],
            "Computer Vision": ["Machine Learning", "Python", "Image Processing"],
            "Transformers": ["Deep Learning", "Attention"],
            "LLM": ["Transformers", "Deep Learning", "NLP"],
            "LangGraph": ["Python", "FastAPI", "Agents", "LLMs"],
            "FastAPI": ["Python", "REST", "JSON"],
            "Docker": ["Linux"],
            "Kubernetes": ["Docker", "Linux"],
            "React": ["JavaScript", "HTML", "CSS"],
            "Python": ["Programming Basics"],
            "Statistics": ["Mathematics", "Probability"],
            "Linear Algebra": ["Mathematics"],
            "Calculus": ["Mathematics"],
            "Attention": ["Matrix Multiplication", "Vectors", "Softmax"],
            "RAG": ["Vector Databases", "Embeddings", "LLMs", "Retrieval"],
            "Agents": ["LLMs", "Function Calling", "Memory", "Planning"],
        }