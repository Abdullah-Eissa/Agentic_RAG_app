from .crews import GetCrews
from .pydantic_schemes import UserBeliefState


class TalkerReasoner:
    
    def __init__(self, generation_client):
        
        get_crew = GetCrews()
        self.belief_state = UserBeliefState()
        
        
    async def run(self, query: str, chat_history):
        belief_crew = self.get_crew.belief_crew()
        
        updated_belief_state = await belief_crew.akickoff(inputs={
            "chat_history": chat_history,
            "current_belief_state": self.belief_state
        })
        
        if updated_belief_state.output and updated_belief_state.output.pydantic:
            self.belief_state = updated_belief_state.output.pydantic
            
        wait_for_reasoner = self._should_talker_wait()
        
        