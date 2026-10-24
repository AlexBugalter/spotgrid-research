"""Discrete elitist GA: tournament selection, uniform crossover, gene mutation."""


def batches(space,rows,seen,rng,population_size,mutation_rate,fitness,stopped,state):
    """Yield a generation's unscored IDs; reserve before dispatch to any worker.

    `state` is a mutable JSON-safe checkpoint. A yielded generation may be only
    partly evaluated when a trial/time budget ends; the remaining IDs are scored
    before selection when resuming.
    """
    size=min(population_size,space.count)
    def tuples(value):return tuple(tuples(x) for x in value) if isinstance(value,(list,tuple)) else value
    if state:
        if state.get('version')!=1:raise ValueError('Неизвестная версия состояния генетического поиска')
        population=list(state['population']);generation=state['generation']
        if (len(population)!=len(set(population)) or not 0<=generation
                or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<space.count for i in population)):
            raise ValueError('Повреждено сохранённое поколение')
        rng.setstate(tuples(state['rng_state']))
        pending=[i for i in population if i not in seen]
    else:
        population=[r['id']-1 for r in sorted(rows,key=fitness)[:size//2]]
        generation=max((r.get('generation',0) for r in rows),default=-1)+1
        pending=[]

    def unseen(reserved):
        for _ in range(50):
            if stopped():return None
            i=rng.randrange(space.count)
            if i not in seen and i not in reserved:return i
        offset=rng.randrange(space.count)
        for j in range(space.count):
            if j%256==0 and stopped():return None
            i=(offset+j)%space.count
            if i not in seen and i not in reserved:return i
        return None

    if not state:
        reserved=set()
        while len(population)<size and len(seen)+len(reserved)<space.count:
            i=unseen(reserved)
            if i is None:return
            population.append(i);pending.append(i);reserved.add(i)
    while not stopped():
        state.update(version=1,population=list(population),generation=generation,
                     pending=list(pending),rng_state=rng.getstate())
        if pending:
            yield list(pending),generation
            if any(i not in seen for i in pending):return
        if len(seen)>=space.count:return
        generation+=1
        known={r['id']-1:r for r in rows}
        ranked=sorted(population,key=lambda i:fitness(known[i]))
        offspring=ranked[:max(1,size//10)];pending=[];reserved=set();attempts=0
        while len(offspring)<size and len(seen)+len(reserved)<space.count:
            if stopped():return
            attempts+=1
            if attempts<=size*20:
                def parent():return min(rng.choices(population,k=min(3,len(population))),key=lambda i:fitness(known[i]))
                i=space.index(child(space.coords(parent()),space.coords(parent()),space.shape,mutation_rate,rng))
                if i in seen or i in reserved:continue
            else:
                i=unseen(reserved)
                if i is None:return
            offspring.append(i);pending.append(i);reserved.add(i)
        population=offspring
def child(left,right,shape,mutation_rate,rng):
    genes=[]
    for a,b,n in zip(left,right,shape):
        value=a if rng.random()<.5 else b
        if rng.random()<mutation_rate and n>1:
            # Both distant exploration and local changes stay on the user's grid.
            if rng.random()<.5:value=rng.randrange(n)
            else:value=max(0,min(n-1,value+rng.choice((-1,1))*rng.randint(1,max(1,n//8))))
        genes.append(value)
    return tuple(genes)


def candidates(space,rows,seen,rng,population_size,mutation_rate,fitness,stopped):
    size=min(population_size,space.count)
    population=[r['id']-1 for r in sorted(rows,key=fitness)[:size//2]]
    previous_generation=max((r.get('generation',0) for r in rows),default=-1)
    generation=previous_generation+1

    def unseen():
        for _ in range(50):
            if stopped():return None
            index=rng.randrange(space.count)
            if index not in seen:return index
        offset=rng.randrange(space.count)
        for j in range(space.count):
            if j%256==0 and stopped():return None
            index=(offset+j)%space.count
            if index not in seen:return index
        return None

    while len(population)<size and len(seen)<space.count:
        index=unseen()
        if index is None:return
        population.append(index)
        yield index,generation

    while len(seen)<space.count and not stopped():
        generation+=1
        known={r['id']-1:r for r in rows}
        ranked=sorted(population,key=lambda i:fitness(known[i]))
        elite_count=max(1,size//10)
        offspring=ranked[:elite_count]
        attempts=0
        while len(offspring)<size and len(seen)<space.count:
            if stopped():return
            attempts+=1
            if attempts<=size*20:
                def parent():return min(rng.choices(population,k=min(3,len(population))),key=lambda i:fitness(known[i]))
                index=space.index(child(space.coords(parent()),space.coords(parent()),space.shape,mutation_rate,rng))
                if index in seen:continue
            else:
                # Prevent a converged population or zero mutation from stalling.
                index=unseen()
                if index is None:return
            offspring.append(index)
            yield index,generation
        population=offspring
