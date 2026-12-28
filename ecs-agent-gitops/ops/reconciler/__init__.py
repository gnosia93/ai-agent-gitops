"""ECS 용 pull 방식 GitOps reconciler.

Argo CD 가 Kubernetes 에서 하는 일을 ECS 에서 최소한으로 재현한다.
  1. Git(Gitea) main 의 deploy/<service>/service.yaml 을 읽는다 (desired state)
  2. ECS 서비스의 실제 상태(live)와 비교한다
  3. 다르면 Task Definition 을 등록하고 서비스를 생성/업데이트한다 (drift 도 Git 상태로 되돌림 = selfHeal)
  4. 서비스 태그에 적용한 revision / spec hash / 상태를 남긴다

배포가 circuit breaker 로 롤백되면 같은 spec 을 다시 밀어 넣지 않고 status=Failed 로 표시한 뒤
새 커밋이 올 때까지 기다린다 (무한 재배포 방지). 이 상태가 운영 에이전트의 감지 신호가 된다.
"""
