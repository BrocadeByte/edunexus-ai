package io.github.brocadebyte.edunexus.trade.service.impl;

import cn.hutool.core.collection.CollUtil;
import com.baomidou.mybatisplus.core.toolkit.IdWorker;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import io.github.brocadebyte.edunexus.api.client.course.CourseClient;
import io.github.brocadebyte.edunexus.api.client.promotion.PromotionClient;
import io.github.brocadebyte.edunexus.api.constants.CourseStatus;
import io.github.brocadebyte.edunexus.api.dto.course.CourseSimpleInfoDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.CouponDiscountDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCouponDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCourseDTO;
import io.github.brocadebyte.edunexus.api.dto.trade.OrderBasicDTO;
import io.github.brocadebyte.edunexus.common.autoconfigure.mq.RabbitMqHelper;
import io.github.brocadebyte.edunexus.common.constants.MqConstants;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.common.exceptions.BadRequestException;
import io.github.brocadebyte.edunexus.common.exceptions.BizIllegalException;
import io.github.brocadebyte.edunexus.common.exceptions.DbException;
import io.github.brocadebyte.edunexus.common.utils.BeanUtils;
import io.github.brocadebyte.edunexus.common.utils.CollUtils;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.common.utils.WebUtils;
import io.github.brocadebyte.edunexus.pay.sdk.dto.PayResultDTO;
import io.github.brocadebyte.edunexus.trade.config.TradeProperties;
import io.github.brocadebyte.edunexus.trade.constants.OrderCancelReason;
import io.github.brocadebyte.edunexus.trade.constants.OrderStatus;
import io.github.brocadebyte.edunexus.trade.constants.RefundStatus;
import io.github.brocadebyte.edunexus.trade.constants.TradeErrorInfo;
import io.github.brocadebyte.edunexus.trade.domain.dto.OrderPreviewCredential;
import io.github.brocadebyte.edunexus.trade.domain.dto.PlaceOrderDTO;
import io.github.brocadebyte.edunexus.trade.domain.po.Order;
import io.github.brocadebyte.edunexus.trade.domain.po.OrderDetail;
import io.github.brocadebyte.edunexus.trade.domain.query.OrderPageQuery;

import io.github.brocadebyte.edunexus.trade.domain.vo.*;
import io.github.brocadebyte.edunexus.trade.mapper.OrderMapper;
import io.github.brocadebyte.edunexus.trade.service.ICartService;
import io.github.brocadebyte.edunexus.trade.service.IOrderDetailService;
import io.github.brocadebyte.edunexus.trade.service.IOrderService;
import io.github.brocadebyte.edunexus.trade.service.OrderPlacementTransactionExecutor;
import io.github.brocadebyte.edunexus.trade.service.OrderPreviewCredentialStore;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.redisson.api.RLock;
import org.redisson.api.RedissonClient;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;

import static io.github.brocadebyte.edunexus.common.constants.ErrorInfo.Msg.OPERATE_FAILED;
import static io.github.brocadebyte.edunexus.trade.constants.TradeErrorInfo.ORDER_ALREADY_FINISH;
import static io.github.brocadebyte.edunexus.trade.constants.TradeErrorInfo.ORDER_NOT_EXISTS;

/**
 * <p>
 * 订单 服务实现类
 * </p>
 *
 * @author 虎哥
 * @since 2022-08-29
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class OrderServiceImpl extends ServiceImpl<OrderMapper, Order> implements IOrderService {

    private static final String AI_INTERNAL_SERVICE = "edunexus-ai-agent";
    private static final String AI_ORDER_SOURCE = "AI_ASSISTANT";
    private static final String PORTAL_ORDER_SOURCE = "PORTAL";
    private static final String PREVIEW_STATUS = "PREVIEW";
    private static final String ORDER_LOCK_PREFIX = "trade:order:place:";

    private final CourseClient courseClient;
    private final IOrderDetailService detailService;
    private final ICartService cartService;
    private final TradeProperties tradeProperties;
    private final RabbitMqHelper rabbitMqHelper;
    private final PromotionClient promotionClient;
    private final OrderPreviewCredentialStore previewCredentialStore;
    private final RedissonClient redissonClient;
    private final OrderPlacementTransactionExecutor transactionExecutor;

    @Override
    public PlaceOrderResultVO placeOrder(PlaceOrderDTO placeOrderDTO) {
        Long userId = UserContext.getUser();
        requireValidIds(placeOrderDTO.getCourseIds(), false);
        requireValidIds(placeOrderDTO.getCouponIds(), true);
        List<Long> courseIds = normalizeIds(placeOrderDTO.getCourseIds());
        List<Long> couponIds = normalizeIds(placeOrderDTO.getCouponIds());
        Long orderId = placeOrderDTO.getOrderId();
        RLock lock = redissonClient.getLock(ORDER_LOCK_PREFIX + orderId);
        boolean locked = false;
        try {
            locked = lock.tryLock(5, TimeUnit.SECONDS);
            if (!locked) {
                throw new BizIllegalException("下单请求正在处理中，请勿重复提交");
            }
            PlaceOrderResultVO existing = queryIdempotentResult(orderId, userId, courseIds, couponIds);
            if (existing != null) {
                return existing;
            }
            OrderPreviewCredential credential = validatePreviewCredential(
                    orderId, userId, courseIds, couponIds);
            PlaceOrderResultVO result = transactionExecutor.execute(
                    () -> createOrder(orderId, userId, courseIds, couponIds));
            if (result == null) {
                throw new DbException(TradeErrorInfo.PLACE_ORDER_FAILED);
            }
            try {
                previewCredentialStore.markOrdered(credential);
            } catch (DataAccessException e) {
                // 订单已提交时以数据库为准；重复请求仍可按 orderId 从数据库幂等回放。
                log.error("订单预览审计状态更新失败，orderId={}，userId={}", orderId, userId, e);
            }
            log.info("订单创建完成，orderId={}，userId={}，source={}，requestId={}",
                    orderId, userId, credential.getSource(), WebUtils.getRequestId());
            return result;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new BizIllegalException("下单请求已中断，请查询订单结果后重试");
        } catch (DuplicateKeyException e) {
            PlaceOrderResultVO existing = queryIdempotentResult(orderId, userId, courseIds, couponIds);
            if (existing != null) {
                return existing;
            }
            throw new DbException(TradeErrorInfo.DUPLICATE_ORDER_FAILED);
        } finally {
            if (locked && lock.isHeldByCurrentThread()) {
                lock.unlock();
            }
        }
    }

    private PlaceOrderResultVO createOrder(
            Long orderId, Long userId, List<Long> courseIds, List<Long> couponIds) {
        // 最终下单必须重新查询课程状态和价格，不能信任预览或前端金额。
        List<CourseSimpleInfoDTO> courseInfos = getOnShelfCourse(courseIds);
        // 2.封装订单信息
        Order order = new Order();
        // 2.1.计算订单金额
        Integer totalAmount = courseInfos.stream()
                .map(CourseSimpleInfoDTO::getPrice).reduce(Integer::sum).orElse(0);
        // 2.2.计算优惠金额
        order.setDiscountAmount(0);
        CouponDiscountDTO discount = null;
        if (CollUtils.isNotEmpty(couponIds)) {
            List<OrderCourseDTO> orderCourses = courseInfos.stream()
                    .map(c -> new OrderCourseDTO().setId(c.getId()).setCateId(c.getThirdCateId()).setPrice(c.getPrice()))
                    .collect(Collectors.toList());
            discount = promotionClient.queryDiscountDetailByOrder(new OrderCouponDTO(couponIds, orderCourses));
            if (discount == null || !sameIds(couponIds, discount.getIds())
                    || discount.getDiscountAmount() == null
                    || discount.getDiscountAmount() < 0
                    || discount.getDiscountAmount() > totalAmount
                    || discount.getDiscountDetail() == null) {
                throw new BizIllegalException(TradeErrorInfo.ORDER_COUPON_INVALID);
            }
            order.setDiscountAmount(discount.getDiscountAmount());
            order.setCouponIds(normalizeIds(discount.getIds()));
        }
        Integer realAmount = totalAmount - order.getDiscountAmount();
        // 2.3.封装其它信息
        order.setUserId(userId);
        order.setTotalAmount(totalAmount);
        order.setRealAmount(realAmount);
        order.setStatus(OrderStatus.NO_PAY.getValue());
        order.setMessage(OrderStatus.NO_PAY.getProgressName());
        // 2.4.订单id
        order.setId(orderId);

        // 3.封装订单详情
        List<OrderDetail> orderDetails = new ArrayList<>(courseInfos.size());
        for (CourseSimpleInfoDTO courseInfo : courseInfos) {
            Integer discountValue = discount == null ?
                    0 : discount.getDiscountDetail().getOrDefault(courseInfo.getId(), 0);
            orderDetails.add(packageOrderDetail(courseInfo, order, discountValue));
        }

        // 4.写入数据库；外层显式事务确保订单和明细原子提交。
        saveOrderAndDetails(order, orderDetails);

        // 5.删除购物车数据
        cartService.deleteCartByUserAndCourseIds(userId, courseIds);

        // 6.核销优惠券
        if (discount != null && CollUtil.isNotEmpty(discount.getIds())) {
            promotionClient.writeOffCoupon(discount.getIds());
        }

        // 7.构建下单结果
        return PlaceOrderResultVO.builder()
                .orderId(orderId)
                .payAmount(realAmount)
                .status(order.getStatus())
                .payOutTime(LocalDateTime.now().plusMinutes(tradeProperties.getPayOrderTTLMinutes()))
                .build();
    }

    private OrderPreviewCredential validatePreviewCredential(
            Long orderId, Long userId, List<Long> courseIds, List<Long> couponIds) {
        OrderPreviewCredential credential = previewCredentialStore.get(orderId);
        if (credential == null || credential.getExpiresAt() == null
                || credential.getExpiresAt().isBefore(LocalDateTime.now())) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_NOT_EXISTS);
        }
        if (!userId.equals(credential.getUserId())) {
            throw new BadRequestException(TradeErrorInfo.ORDER_PREVIEW_FORBIDDEN);
        }
        if (!PREVIEW_STATUS.equals(credential.getStatus())) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_NOT_EXISTS);
        }
        if (!sameIds(courseIds, credential.getCourseIds())) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_COURSE_CHANGED);
        }
        Set<Long> recommendedCouponIds = new HashSet<>(
                normalizeIds(credential.getRecommendedCouponIds()));
        if (!recommendedCouponIds.containsAll(couponIds)) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_COUPON_CHANGED);
        }
        return credential;
    }

    private PlaceOrderResultVO queryIdempotentResult(
            Long orderId, Long userId, List<Long> courseIds, List<Long> couponIds) {
        Order existing = getById(orderId);
        if (existing == null) {
            return null;
        }
        if (!userId.equals(existing.getUserId())) {
            throw new BadRequestException(TradeErrorInfo.ORDER_PREVIEW_FORBIDDEN);
        }
        List<Long> existingCourseIds = detailService.queryCourseIdsByOrderId(orderId);
        if (!sameIds(courseIds, existingCourseIds)) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_COURSE_CHANGED);
        }
        if (!sameIds(couponIds, existing.getCouponIds())) {
            throw new BizIllegalException(TradeErrorInfo.ORDER_PREVIEW_COUPON_CHANGED);
        }
        return toPlaceOrderResult(existing);
    }

    private PlaceOrderResultVO toPlaceOrderResult(Order order) {
        LocalDateTime payOutTime = null;
        if (OrderStatus.NO_PAY.equalsValue(order.getStatus()) && order.getCreateTime() != null) {
            payOutTime = order.getCreateTime().plusMinutes(tradeProperties.getPayOrderTTLMinutes());
        }
        return PlaceOrderResultVO.builder()
                .orderId(order.getId())
                .payAmount(order.getRealAmount())
                .status(order.getStatus())
                .payOutTime(payOutTime)
                .build();
    }

    private List<CourseSimpleInfoDTO> getOnShelfCourse(List<Long> courseIds) {
        if (CollUtils.isEmpty(courseIds)) {
            throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_EXISTS);
        }
        // 1.查询课程
        List<CourseSimpleInfoDTO> courseInfos = courseClient.getSimpleInfoList(courseIds);
        if (CollUtils.isEmpty(courseInfos)
                || !sameIds(courseIds, courseInfos.stream()
                .map(CourseSimpleInfoDTO::getId).collect(Collectors.toList()))) {
            throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_EXISTS);
        }
        LocalDateTime now = LocalDateTime.now();
        // 2.判断状态
        for (CourseSimpleInfoDTO courseInfo : courseInfos) {
            // 2.1.检查课程是否上架
            if (!CourseStatus.SHELF.equalsValue(courseInfo.getStatus())) {
                throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_FOR_SALE);
            }
            // 2.2.检查课程是否过期
            if (courseInfo.getPurchaseEndTime().isBefore(now)) {
                throw new BizIllegalException(TradeErrorInfo.COURSE_EXPIRED);
            }
        }
        return courseInfos;
    }


    @Override
    @Transactional
    public PlaceOrderResultVO enrolledFreeCourse(Long courseId) {
        Long userId = UserContext.getUser();
        // 1.查询课程信息
        List<Long> cIds = CollUtils.singletonList(courseId);
        List<CourseSimpleInfoDTO> courseInfos = getOnShelfCourse(cIds);
        if (CollUtils.isEmpty(courseInfos)) {
            // 课程不存在
            throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_EXISTS);
        }
        CourseSimpleInfoDTO courseInfo = courseInfos.get(0);
        if (!courseInfo.getFree()) {
            // 非免费课程，直接报错
            throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_FREE);
        }
        // 2.创建订单
        Order order = new Order();
        // 2.1.基本信息
        order.setUserId(userId);
        order.setTotalAmount(0);
        order.setDiscountAmount(0);
        order.setRealAmount(0);
        order.setStatus(OrderStatus.ENROLLED.getValue());
        order.setFinishTime(LocalDateTime.now());
        order.setMessage(OrderStatus.ENROLLED.getProgressName());
        // 2.2.订单id
        Long orderId = IdWorker.getId(order);
        order.setId(orderId);

        // 3.订单详情
        OrderDetail detail = packageOrderDetail(courseInfo, order, 0);

        // 4.写入数据库
        try {
            saveOrderAndDetails(order, CollUtils.singletonList(detail));
        } catch (DuplicateKeyException e) {
            throw new DbException(TradeErrorInfo.DUPLICATE_ORDER_FAILED);
        }

        // 5.发送MQ消息，通知报名成功
        rabbitMqHelper.send(
                MqConstants.Exchange.ORDER_EXCHANGE,
                MqConstants.Key.ORDER_PAY_KEY,
                OrderBasicDTO.builder()
                        .orderId(orderId)
                        .userId(userId)
                        .courseIds(cIds)
                        .finishTime(order.getFinishTime())
                        .build()
        );
        // 6.返回vo
        return PlaceOrderResultVO.builder()
                .orderId(orderId)
                .payAmount(0)
                .status(order.getStatus())
                .build();
    }

    @Override
    public OrderConfirmVO prePlaceOrder(List<Long> courseIds) {
        Long userId = UserContext.getUser();
        requireValidIds(courseIds, false);
        List<Long> normalizedCourseIds = normalizeIds(courseIds);
        // 1.预览同样检查课程当前是否可购买。
        List<CourseSimpleInfoDTO> courseInfos = getOnShelfCourse(normalizedCourseIds);
        List<OrderCourseVO> courses = BeanUtils.copyList(courseInfos, OrderCourseVO.class);
        // 2.计算总价
        int total = courseInfos.stream().mapToInt(CourseSimpleInfoDTO::getPrice).sum();
        // 3.计算折扣
        List<OrderCourseDTO> orderCourses = courseInfos.stream()
                .map(ci -> new OrderCourseDTO().setId(ci.getId()).setCateId(ci.getThirdCateId()).setPrice(ci.getPrice()))
                .collect(Collectors.toList());
        List<CouponDiscountDTO> discountSolution = promotionClient.findDiscountSolution(orderCourses);
        // 4.生成订单id
        long orderId = IdWorker.getId();
        LocalDateTime createdAt = LocalDateTime.now();
        List<Long> recommendedCouponIds = CollUtils.isEmpty(discountSolution)
                ? Collections.emptyList()
                : normalizeIds(discountSolution.stream()
                .filter(Objects::nonNull)
                .map(CouponDiscountDTO::getIds)
                .filter(Objects::nonNull)
                .flatMap(Collection::stream)
                .collect(Collectors.toList()));
        String source = AI_INTERNAL_SERVICE.equals(WebUtils.getHeader("X-Internal-Service"))
                ? AI_ORDER_SOURCE : PORTAL_ORDER_SOURCE;
        previewCredentialStore.save(OrderPreviewCredential.builder()
                .orderId(orderId)
                .userId(userId)
                .courseIds(normalizedCourseIds)
                .recommendedCouponIds(recommendedCouponIds)
                .createdAt(createdAt)
                .expiresAt(createdAt.plusMinutes(tradeProperties.getOrderPreviewTTLMinutes()))
                .status(PREVIEW_STATUS)
                .source(source)
                .build());
        // 5.组织返回
        OrderConfirmVO vo = new OrderConfirmVO();
        vo.setOrderId(orderId);
        vo.setTotalAmount(total);
        vo.setDiscounts(discountSolution);
        vo.setCourses(courses);
        return vo;
    }

    private static List<Long> normalizeIds(List<Long> ids) {
        if (ids == null) {
            return new ArrayList<>();
        }
        return ids.stream()
                .filter(Objects::nonNull)
                .filter(id -> id > 0)
                .distinct()
                .collect(Collectors.toCollection(ArrayList::new));
    }

    private static void requireValidIds(List<Long> ids, boolean allowEmpty) {
        if (ids == null) {
            if (allowEmpty) {
                return;
            }
            throw new BizIllegalException(TradeErrorInfo.COURSE_NOT_EXISTS);
        }
        if ((!allowEmpty && ids.isEmpty())
                || ids.stream().anyMatch(id -> id == null || id <= 0)
                || new HashSet<>(ids).size() != ids.size()) {
            throw new BizIllegalException("提交的业务 ID 不合法，请重新确认");
        }
    }

    private static boolean sameIds(List<Long> left, List<Long> right) {
        List<Long> normalizedLeft = normalizeIds(left);
        List<Long> normalizedRight = normalizeIds(right);
        return normalizedLeft.size() == normalizedRight.size()
                && new HashSet<>(normalizedLeft).equals(new HashSet<>(normalizedRight));
    }

    private OrderDetail packageOrderDetail(CourseSimpleInfoDTO courseInfo, Order order, Integer discountValue) {
        OrderDetail detail = new OrderDetail();
        detail.setUserId(order.getUserId());
        detail.setOrderId(order.getId());
        detail.setStatus(order.getStatus());
        detail.setCourseId(courseInfo.getId());
        detail.setPrice(courseInfo.getPrice());
        detail.setCoverUrl(courseInfo.getCoverUrl());
        detail.setName(courseInfo.getName());
        detail.setValidDuration(courseInfo.getValidDuration());
        detail.setDiscountAmount(discountValue);
        detail.setRealPayAmount(courseInfo.getPrice() - detail.getDiscountAmount());
        return detail;
    }

    @Override
    @Transactional
    public void saveOrderAndDetails(Order order, List<OrderDetail> orderDetails) {
        // 4.1.写订单
        boolean success = save(order);
        if (!success) {
            throw new DbException(TradeErrorInfo.PLACE_ORDER_FAILED);
        }
        // 4.2.写订单详情
        if (orderDetails.size() == 1) {
            success = detailService.save(orderDetails.get(0));
        } else {
            success = detailService.saveBatch(orderDetails);
        }
        if (!success) {
            throw new DbException(TradeErrorInfo.PLACE_ORDER_FAILED);
        }
    }

    @Override
    @Transactional
    public void cancelOrder(Long orderId, OrderCancelReason cancelReason) {
        Long userId = UserContext.getUser();
        // 1.查询订单
        Order order = getById(orderId);
        if (order == null || !userId.equals(order.getUserId())) {
            throw new BadRequestException(ORDER_NOT_EXISTS);
        }
        // 2.判断订单状态是否已经取消，幂等判断
        if (OrderStatus.CLOSED.equalsValue(order.getStatus())) {
            // 订单已经取消，无需重复操作
            return;
        }
        // 3.判断订单是否未支付，只有未支付订单才可以取消
        if (!OrderStatus.NO_PAY.equalsValue(order.getStatus())) {
            throw new BizIllegalException(ORDER_ALREADY_FINISH);
        }
        // 4.可以更新订单状态为取消了
        boolean success = lambdaUpdate()
                .set(Order::getStatus, OrderStatus.CLOSED.getValue())
                .set(Order::getMessage, cancelReason.getMsg())
                .set(Order::getCloseTime, LocalDateTime.now())
                .eq(Order::getStatus, OrderStatus.NO_PAY.getValue())
                .eq(Order::getId, orderId)
                .update();
        if (!success) {
            return;
        }
        // 5.更新订单条目的状态
        detailService.updateStatusByOrderId(orderId, OrderStatus.CLOSED.getValue());

        // 6.退还优惠券
        promotionClient.refundCoupon(order.getCouponIds());
    }

    @Override
    public void deleteOrder(Long id) {
        // 1.获取登录用户
        Long userId = UserContext.getUser();
        // 2.查询订单
        Order order = getById(id);
        if (order == null) {
            return;
        }
        // 3.判断订单所属用户与当前登录用户是否一致
        if (!order.getUserId().equals(userId)) {
            // 不一致，说明不是当前用户的订单，结束
            throw new BadRequestException("不能删除他人订单");
        }
        // 4.删除订单
        boolean success = removeById(id);
        if (!success) {
            throw new DbException(OPERATE_FAILED);
        }
    }

    @Override
    public PageDTO<OrderPageVO> queryMyOrderPage(OrderPageQuery pageQuery) {
        Long userId = UserContext.getUser();
        // 1.分页排序条件
        Page<Order> p = pageQuery.toMpPageDefaultSortByCreateTimeDesc();
        // 2.分页查询订单
        Integer status = pageQuery.getStatus();
        Page<Order> page = lambdaQuery()
                .eq(status != null, Order::getStatus, status)
                .eq(Order::getUserId, userId)
                .page(p);
        // 3.数据判断
        List<Order> records = page.getRecords();
        if (CollUtils.isEmpty(records)) {
            return PageDTO.empty(p);
        }
        // 4.查询订单明细信息
        List<Long> orderIds = records.stream().map(Order::getId).collect(Collectors.toList());
        // 4.1.根据订单id查询订单明细
        List<OrderDetail> details = detailService.queryByOrderIds(orderIds);
        // 4.2.将订单明细分组，key是订单id，值是订单下的所有detail
        Map<Long, List<OrderDetailVO>> detailMap = details.stream()
                .map(od -> BeanUtils.copyBean(od, OrderDetailVO.class))
                .collect(Collectors.groupingBy(OrderDetailVO::getOrderId));
        // 5.转换VO
        List<OrderPageVO> list = new ArrayList<>(orderIds.size());
        for (Order record : records) {
            // 5.1.转换订单
            OrderPageVO v = BeanUtils.toBean(record, OrderPageVO.class);
            list.add(v);
            // 5.2.写入vo
            v.setDetails(detailMap.get(record.getId()));
            v.setStatusDesc(OrderStatus.desc(v.getStatus()));
        }
        return PageDTO.of(page, list);
    }

    @Override
    public OrderVO queryOrderById(Long id) {
        // 1.查询订单
        Order order = getById(id);
        if (order == null || !Objects.equals(UserContext.getUser(), order.getUserId())) {
            throw new BadRequestException(ORDER_NOT_EXISTS);
        }
        // 2.查询订单详情
        List<OrderDetail> details = detailService.queryByOrderId(id);
        // 3.转换VO
        // 3.1.订单
        OrderVO vo = BeanUtils.toBean(order, OrderVO.class);
        // 3.2.订单详情
        List<OrderDetailVO> dvs = BeanUtils.copyList(details, OrderDetailVO.class, (d, v) -> v.setCanRefund(
                // 订单已经支付，且 退款没有在进行中，标记为可退款状态
                OrderStatus.canRefund(d.getStatus()) && !RefundStatus.inProgress(v.getRefundStatus())
        ));
        vo.setDetails(dvs);
        // 3.3.订单进度
        vo.setProgressNodes(detailService.packageProgressNodes(order, null));

        // 3.4.优惠明细
        List<String> rules = promotionClient.queryDiscountRules(order.getCouponIds());
        vo.setCouponDesc(String.join("/", rules));
        return vo;
    }

    @Override
    public PlaceOrderResultVO queryOrderStatus(Long orderId) {
        // 1.查询订单
        Order order = getById(orderId);
        if (order == null || !Objects.equals(UserContext.getUser(), order.getUserId())) {
            throw new BizIllegalException(ORDER_NOT_EXISTS);
        }
        return toPlaceOrderResult(order);
    }

    @Override
    @Transactional
    public void handlePaySuccess(PayResultDTO payResult) {
        // 1.查询订单
        Order order = getById(payResult.getBizOrderId());
        if (order == null) {
            return;
        }
        // 2.更新订单状态
        Order o = new Order();
        o.setId(order.getId());
        o.setStatus(OrderStatus.PAYED.getValue());
        o.setPayTime(payResult.getSuccessTime());
        o.setPayChannel(payResult.getPayChannel());
        o.setPayOrderNo(payResult.getPayOrderNo());
        o.setMessage("用户支付成功");
        updateById(o);
        // 3.更新订单条目
        detailService.markDetailSuccessByOrderId(o.getId(), payResult.getPayChannel(), payResult.getSuccessTime());
        // 4.查询订单包含的课程信息
        List<Long> cIds = detailService.queryCourseIdsByOrderId(o.getId());
        // 5.发送MQ消息，通知报名成功
        rabbitMqHelper.send(
                MqConstants.Exchange.ORDER_EXCHANGE,
                MqConstants.Key.ORDER_PAY_KEY,
                OrderBasicDTO.builder()
                        .orderId(o.getId()).userId(order.getUserId()).courseIds(cIds)
                        .finishTime(o.getPayTime())
                        .build()
        );
    }

}
